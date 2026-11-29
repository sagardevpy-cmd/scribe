"""Narrow identity path: phone OTP challenges, users, web sessions and rate limits.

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
from app.errors import AppError, rate_limited, validation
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
    conn: AsyncConnection, settings: Settings, bucket: str, key: str, limit: int, *, record: bool = True
) -> None:
    key_hash = _keyed_hash(settings, f"{bucket}:{key}")
    await _lock(conn, f"rl:{bucket}:{key_hash}")
    since = utcnow() - RATE_WINDOW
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
        retry = max(1, int((oldest + RATE_WINDOW - utcnow()).total_seconds())) if oldest else 60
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
            SELECT s.id AS session_id, u.id AS user_id, u.is_sample, u.display_name, u.preferred_language,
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
        SELECT u.id, u.display_name,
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
        }
        for r in rows
    }
