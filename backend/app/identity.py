"""Narrow identity path: email/password and phone OTP sign-in, users, web sessions and rate limits.

These tables are global (not workspace scoped) and are touched only from this module.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.config import Settings
from app.db import execute, fetch_all, fetch_one, scalar
from app.domain.values import utcnow
from app.errors import AppError, conflict, rate_limited, validation
from app.passwords import PasswordHasherPort, mask_email, normalize_email, password_problem
from app.sms import SmsAdapter, code_digest, generate_code, mask_phone, provider_unavailable

OTP_TTL = timedelta(minutes=10)
OTP_RESEND = timedelta(seconds=30)
OTP_MAX_ATTEMPTS = 5
RATE_WINDOW = timedelta(hours=1)

_E164 = re.compile(r"^\+[1-9]\d{7,14}$")
_INDIA_MOBILE = re.compile(r"^\+91[6-9]\d{9}$")
_CODE = re.compile(r"^\d{4,10}$")


@dataclass(frozen=True)
class Actor:
    user_id: UUID
    session_id: UUID
    is_sample: bool
    phone: str | None
    display_name: str | None
    preferred_language: str | None
    email: str | None = None


def otp_invalid() -> AppError:
    return AppError(400, "otp_invalid", "That code is not valid. Request a new code and try again.")


def normalize_phone(raw: str) -> str:
    phone = re.sub(r"[\s\-().]", "", raw or "")
    if phone.startswith("00"):
        phone = "+" + phone[2:]
    if not _E164.match(phone):
        raise validation({"phone": "Enter a phone number with country code, for example +919812345678."})
    if phone.startswith("+91") and not _INDIA_MOBILE.match(phone):
        raise validation({"phone": "Enter a 10-digit Indian mobile number after +91."})
    return phone


def _keyed_hash(settings: Settings, value: str) -> str:
    return hmac.new(settings.otp_hmac_key(), value.encode(), hashlib.sha256).hexdigest()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def _lock(conn: AsyncConnection, key: str) -> None:
    await execute(conn, "SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))", {"k": key})


async def check_rate_limit(
    conn: AsyncConnection,
    settings: Settings,
    bucket: str,
    key: str,
    limit: int,
    *,
    record: bool = True,
    window: timedelta = RATE_WINDOW,
) -> None:
    key_hash = _keyed_hash(settings, f"{bucket}:{key}")
    await _lock(conn, f"rl:{bucket}:{key_hash}")
    since = utcnow() - window
    count = await scalar(
        conn,
        "SELECT count(*) FROM rate_limit_hit WHERE bucket = :b AND key_hash = :k AND created_at > :since",
        {"b": bucket, "k": key_hash, "since": since},
    )
    if count >= limit:
        oldest = await scalar(
            conn,
            "SELECT min(created_at) FROM rate_limit_hit WHERE bucket = :b AND key_hash = :k AND created_at > :since",
            {"b": bucket, "k": key_hash, "since": since},
        )
        retry = max(1, int((oldest + window - utcnow()).total_seconds())) if oldest else 60
        raise rate_limited(retry)
    if record:
        await execute(
            conn, "INSERT INTO rate_limit_hit (bucket, key_hash) VALUES (:b, :k)", {"b": bucket, "k": key_hash}
        )


async def request_otp(
    engine: AsyncEngine, settings: Settings, adapter: SmsAdapter | None, raw_phone: str, client_ip: str
) -> dict[str, Any]:
    phone = normalize_phone(raw_phone)
    if adapter is None:
        raise provider_unavailable()
    now = utcnow()
    challenge_id = uuid.uuid4()
    code = generate_code() if adapter.generates_code_locally else None
    async with engine.begin() as conn:
        await _lock(conn, f"otp:{phone}")
        latest = await fetch_one(
            conn,
            "SELECT resend_available_at FROM otp_challenge WHERE phone = :p ORDER BY created_at DESC LIMIT 1",
            {"p": phone},
        )
        if latest and latest["resend_available_at"] > now:
            raise rate_limited(max(1, int((latest["resend_available_at"] - now).total_seconds()) + 1))
        await check_rate_limit(conn, settings, "otp_phone", phone, settings.otp_phone_hourly_limit)
        await check_rate_limit(conn, settings, "otp_ip", client_ip, settings.otp_ip_hourly_limit)
        await execute(
            conn,
            "UPDATE otp_challenge SET expires_at = least(expires_at, :now) "
            "WHERE phone = :p AND consumed_at IS NULL AND expires_at > :now",
            {"p": phone, "now": now},
        )
        await execute(
            conn,
            """
            INSERT INTO otp_challenge (id, phone, provider, code_digest, requester_ip, expires_at,
                                       resend_available_at, max_attempts)
            VALUES (:id, :p, :provider, :digest, :ip, :exp, :resend, :max)
            """,
            {
                "id": challenge_id,
                "p": phone,
                "provider": adapter.name,
                "digest": code_digest(settings.otp_hmac_key(), str(challenge_id), code) if code else None,
                "ip": _keyed_hash(settings, f"ip:{client_ip}"),
                "exp": now + OTP_TTL,
                "resend": now + OTP_RESEND,
                "max": OTP_MAX_ATTEMPTS,
            },
        )
    status = "failed"
    try:
        await adapter.send(phone, code)
        status = "sent"
    finally:
        async with engine.begin() as conn:
            await execute(
                conn, "UPDATE otp_challenge SET delivery_status = :s WHERE id = :id", {"s": status, "id": challenge_id}
            )
    return {"challenge_id": challenge_id, "expires_at": now + OTP_TTL, "resend_available_at": now + OTP_RESEND}


async def verify_otp(
    engine: AsyncEngine, settings: Settings, adapter: SmsAdapter | None, challenge_id: str, code: str
) -> UUID:
    if adapter is None:
        raise provider_unavailable()
    try:
        cid = UUID(str(challenge_id))
    except ValueError as exc:
        raise otp_invalid() from exc
    if not isinstance(code, str) or not _CODE.match(code):
        raise otp_invalid()
    now = utcnow()
    outcome: str
    phone: str
    async with engine.begin() as conn:
        ch = await fetch_one(conn, "SELECT * FROM otp_challenge WHERE id = :id FOR UPDATE", {"id": cid})
        if (
            ch is None
            or ch["consumed_at"] is not None
            or ch["expires_at"] <= now
            or ch["attempts"] >= ch["max_attempts"]
            or ch["provider"] != adapter.name
        ):
            raise otp_invalid()
        phone = ch["phone"]
        await execute(conn, "UPDATE otp_challenge SET attempts = attempts + 1 WHERE id = :id", {"id": cid})
        if ch["code_digest"] is not None:
            expected = ch["code_digest"]
            ok = hmac.compare_digest(expected, code_digest(settings.otp_hmac_key(), str(cid), code))
            if ok:
                await execute(
                    conn, "UPDATE otp_challenge SET consumed_at = :now WHERE id = :id", {"now": now, "id": cid}
                )
                user_id = await _find_or_create_phone_user(conn, phone)
                return user_id
            outcome = "wrong"
        else:
            outcome = "remote"
    if outcome == "wrong":
        raise otp_invalid()
    if not await adapter.check(phone, code):
        raise otp_invalid()
    async with engine.begin() as conn:
        consumed = await scalar(
            conn,
            "UPDATE otp_challenge SET consumed_at = now() "
            "WHERE id = :id AND consumed_at IS NULL AND expires_at > now() RETURNING id",
            {"id": cid},
        )
        if consumed is None:
            raise otp_invalid()
        return await _find_or_create_phone_user(conn, phone)


async def _find_or_create_phone_user(conn: AsyncConnection, phone: str) -> UUID:
    await _lock(conn, f"user:{phone}")
    existing = await scalar(
        conn,
        "SELECT user_id FROM channel_identity WHERE provider = 'phone_otp' AND provider_contact_id = :p",
        {"p": phone},
    )
    if existing:
        return existing
    user_id = uuid.uuid4()
    await execute(conn, "INSERT INTO app_user (id, is_sample) VALUES (:id, false)", {"id": user_id})
    await execute(
        conn,
        """
        INSERT INTO channel_identity (id, user_id, provider, provider_contact_id, normalised_phone, verified_at)
        VALUES (:id, :uid, 'phone_otp', :p, :p, now())
        """,
        {"id": uuid.uuid4(), "uid": user_id, "p": phone},
    )
    return user_id


async def create_sample_user(conn: AsyncConnection) -> UUID:
    user_id = uuid.uuid4()
    await execute(
        conn,
        "INSERT INTO app_user (id, display_name, is_sample) VALUES (:id, 'Sample reviewer (fictional)', true)",
        {"id": user_id},
    )
    return user_id


async def create_session(conn: AsyncConnection, settings: Settings, user_id: UUID) -> str:
    token = secrets.token_urlsafe(32)
    await execute(
        conn,
        "INSERT INTO web_session (id, user_id, token_hash, expires_at) VALUES (:id, :uid, :h, :exp)",
        {
            "id": uuid.uuid4(),
            "uid": user_id,
            "h": token_hash(token),
            "exp": utcnow() + timedelta(days=settings.session_ttl_days),
        },
    )
    return token


async def resolve_session(engine: AsyncEngine, token: str | None) -> Actor | None:
    if not token or len(token) > 200:
        return None
    async with engine.begin() as conn:
        row = await fetch_one(
            conn,
            """
            SELECT s.id AS session_id, u.id AS user_id, u.is_sample, u.display_name, u.preferred_language, u.email,
                   (SELECT ci.provider_contact_id FROM channel_identity ci
                     WHERE ci.user_id = u.id AND ci.provider = 'phone_otp' LIMIT 1) AS phone
            FROM web_session s JOIN app_user u ON u.id = s.user_id
            WHERE s.token_hash = :h AND s.revoked_at IS NULL AND s.expires_at > now() AND u.status = 'active'
            """,
            {"h": token_hash(token)},
        )
        if row is None:
            return None
        await execute(
            conn,
            "UPDATE web_session SET last_seen_at = now() WHERE id = :id "
            "AND (last_seen_at IS NULL OR last_seen_at < now() - interval '5 minutes')",
            {"id": row["session_id"]},
        )
    return Actor(
        user_id=row["user_id"],
        session_id=row["session_id"],
        is_sample=row["is_sample"],
        phone=row["phone"],
        display_name=row["display_name"],
        preferred_language=row["preferred_language"],
        email=row["email"],
    )


async def revoke_session(engine: AsyncEngine, session_id: UUID) -> None:
    async with engine.begin() as conn:
        await execute(
            conn, "UPDATE web_session SET revoked_at = now() WHERE id = :id AND revoked_at IS NULL", {"id": session_id}
        )


async def public_users(conn: AsyncConnection, user_ids: list[UUID]) -> dict[UUID, dict[str, Any]]:
    if not user_ids:
        return {}
    rows = await fetch_all(
        conn,
        """
        SELECT u.id, u.display_name, u.email,
               (SELECT ci.provider_contact_id FROM channel_identity ci
                 WHERE ci.user_id = u.id AND ci.provider = 'phone_otp' LIMIT 1) AS phone
        FROM app_user u WHERE u.id = ANY(:ids)
        """,
        {"ids": list(user_ids)},
    )
    return {
        r["id"]: {
            "id": str(r["id"]),
            "display_name": r["display_name"],
            "phone_masked": mask_phone(r["phone"]) if r["phone"] else None,
            "email_masked": mask_email(r["email"]) if r["email"] else None,
        }
        for r in rows
    }


def invalid_credentials() -> AppError:
    return AppError(401, "invalid_credentials", "That email and password do not match. Check them and try again.")


async def record_hit(engine: AsyncEngine, settings: Settings, bucket: str, key: str) -> None:
    async with engine.begin() as conn:
        await execute(
            conn,
            "INSERT INTO rate_limit_hit (bucket, key_hash) VALUES (:b, :k)",
            {"b": bucket, "k": _keyed_hash(settings, f"{bucket}:{key}")},
        )


def _display_name(raw: object) -> str | None:
    if raw is None:
        return None
    if not isinstance(raw, str) or not 1 <= len(raw.strip()) <= 80:
        raise validation({"display_name": "Use 1 to 80 characters."})
    return raw.strip()


async def signup_with_password(
    engine: AsyncEngine, settings: Settings, hasher: PasswordHasherPort, body: dict[str, Any], client_ip: str
) -> UUID:
    errors: dict[str, str] = {}
    email = normalize_email(body.get("email"))
    if email is None:
        errors["email"] = "Enter a valid email address, for example name@example.com."
    problem = password_problem(body.get("password"), email)
    if problem:
        errors["password"] = problem
    try:
        display_name = _display_name(body.get("display_name"))
    except AppError as exc:
        errors.update(exc.details.get("fields", {}))
        display_name = None
    if errors:
        raise validation(errors)
    assert email is not None
    async with engine.begin() as conn:
        await check_rate_limit(conn, settings, "signup_ip", client_ip, settings.signup_ip_hourly_limit)
    password_hash = await hasher.hash(body["password"])
    async with engine.begin() as conn:
        await _lock(conn, f"email:{email}")
        if await scalar(conn, "SELECT 1 FROM app_user WHERE lower(email) = :e", {"e": email}):
            # Revealing an existing account on sign-up is accepted (D38); log-in errors never enumerate.
            raise conflict("email_taken", "An account with this email already exists. Log in instead.")
        user_id = uuid.uuid4()
        await execute(
            conn,
            "INSERT INTO app_user (id, display_name, is_sample, email, password_hash, password_changed_at) "
            "VALUES (:id, :name, false, :e, :h, now())",
            {"id": user_id, "name": display_name, "e": email, "h": password_hash},
        )
    return user_id


async def login_with_password(
    engine: AsyncEngine, settings: Settings, hasher: PasswordHasherPort, body: dict[str, Any], client_ip: str
) -> UUID:
    email = normalize_email(body.get("email"))
    password = body.get("password")
    if not isinstance(password, str) or not password or len(password) > 1024:
        raise validation({"password": "Enter your password."})
    window = timedelta(minutes=settings.login_failure_window_minutes)
    rl_key = f"{email or str(body.get('email'))[:254]}|{client_ip}"
    async with engine.begin() as conn:
        await check_rate_limit(
            conn, settings, "login_fail", rl_key, settings.login_failure_limit, record=False, window=window
        )
        row = (
            await fetch_one(
                conn,
                "SELECT id, password_hash, status, is_sample FROM app_user WHERE lower(email) = :e",
                {"e": email},
            )
            if email
            else None
        )
    usable = row is not None and row["status"] == "active" and not row["is_sample"]
    stored = row["password_hash"] if usable and row is not None else None
    ok = await hasher.verify(stored, password)
    if not ok or row is None:
        await record_hit(engine, settings, "login_fail", rl_key)
        raise invalid_credentials()
    if stored and hasher.needs_rehash(stored):
        new_hash = await hasher.hash(password)
        async with engine.begin() as conn:
            await execute(
                conn,
                "UPDATE app_user SET password_hash = :h WHERE id = :id AND password_hash = :old",
                {"h": new_hash, "id": row["id"], "old": stored},
            )
    return row["id"]


async def change_password(
    engine: AsyncEngine, settings: Settings, hasher: PasswordHasherPort, actor: Actor, body: dict[str, Any]
) -> None:
    if actor.is_sample or not actor.email:
        raise AppError(403, "forbidden", "This account does not use a password.")
    current = body.get("current_password")
    new = body.get("new_password")
    problem = password_problem(new, actor.email)
    if problem:
        raise validation({"new_password": problem})
    if not isinstance(current, str) or not current or len(current) > 1024:
        raise validation({"current_password": "Enter your current password."})
    window = timedelta(minutes=settings.login_failure_window_minutes)
    async with engine.begin() as conn:
        await check_rate_limit(
            conn,
            settings,
            "password_change",
            str(actor.user_id),
            settings.login_failure_limit,
            record=False,
            window=window,
        )
        stored = await scalar(conn, "SELECT password_hash FROM app_user WHERE id = :id", {"id": actor.user_id})
    if not await hasher.verify(stored, current):
        await record_hit(engine, settings, "password_change", str(actor.user_id))
        raise AppError(400, "invalid_current_password", "Your current password is not correct.")
    assert isinstance(new, str)
    new_hash = await hasher.hash(new)
    async with engine.begin() as conn:
        await execute(
            conn,
            "UPDATE app_user SET password_hash = :h, password_changed_at = now() WHERE id = :id",
            {"h": new_hash, "id": actor.user_id},
        )
        await execute(
            conn,
            "UPDATE web_session SET revoked_at = now() WHERE user_id = :uid AND id <> :sid AND revoked_at IS NULL",
            {"uid": actor.user_id, "sid": actor.session_id},
        )
