from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Request, Response
from fastapi.responses import JSONResponse

from app.deps import ActorDep, EngineDep, OptionalActorDep, PasswordsDep, SettingsDep, SmsDep, client_ip
from app.domain.account import build_me, start_sample_session
from app.domain.values import iso_z
from app.errors import AppError, validation
from app.identity import (
    change_password,
    create_session,
    login_with_password,
    request_otp,
    resolve_session,
    revoke_session,
    signup_with_password,
    verify_otp,
)
from app.security import clear_session_cookie, set_session_cookie

router = APIRouter(prefix="/api")


def require_phone_otp(settings: SettingsDep) -> None:
    if not settings.phone_otp_enabled:
        raise AppError(404, "not_found", "Not found.")


async def _session_response(
    engine: EngineDep, settings: SettingsDep, previous: OptionalActorDep, user_id: Any, status_code: int = 200
) -> JSONResponse:
    if previous is not None:
        await revoke_session(engine, previous.session_id)
    async with engine.begin() as conn:
        token = await create_session(conn, settings, user_id)
    new_actor = await resolve_session(engine, token)
    assert new_actor is not None
    response = JSONResponse(await build_me(engine, new_actor), status_code=status_code)
    set_session_cookie(response, token, settings)
    return response


@router.post("/auth/signup", status_code=201)
async def signup(
    request: Request,
    engine: EngineDep,
    settings: SettingsDep,
    passwords: PasswordsDep,
    actor: OptionalActorDep,
    body: dict[str, Any] = Body(...),
) -> JSONResponse:
    user_id = await signup_with_password(engine, settings, passwords, body, client_ip(request))
    return await _session_response(engine, settings, actor, user_id, status_code=201)


@router.post("/auth/login")
async def login(
    request: Request,
    engine: EngineDep,
    settings: SettingsDep,
    passwords: PasswordsDep,
    actor: OptionalActorDep,
    body: dict[str, Any] = Body(...),
) -> JSONResponse:
    user_id = await login_with_password(engine, settings, passwords, body, client_ip(request))
    return await _session_response(engine, settings, actor, user_id)


@router.post("/auth/password", status_code=204)
async def password_change(
    engine: EngineDep, settings: SettingsDep, passwords: PasswordsDep, actor: ActorDep, body: dict[str, Any] = Body(...)
) -> Response:
    await change_password(engine, settings, passwords, actor, body)
    return Response(status_code=204)


@router.post("/auth/otp/request", status_code=202, dependencies=[Depends(require_phone_otp)])
async def otp_request(
    request: Request, engine: EngineDep, settings: SettingsDep, sms: SmsDep, body: dict[str, Any] = Body(...)
) -> dict[str, Any]:
    phone = body.get("phone")
    if not isinstance(phone, str):
        raise validation({"phone": "Enter a phone number with country code, for example +919812345678."})
    out = await request_otp(engine, settings, sms, phone, client_ip(request))
    return {
        "challenge_id": str(out["challenge_id"]),
        "expires_at": iso_z(out["expires_at"]),
        "resend_available_at": iso_z(out["resend_available_at"]),
    }


@router.post("/auth/otp/verify", dependencies=[Depends(require_phone_otp)])
async def otp_verify(
    engine: EngineDep, settings: SettingsDep, sms: SmsDep, actor: OptionalActorDep, body: dict[str, Any] = Body(...)
) -> JSONResponse:
    user_id = await verify_otp(engine, settings, sms, str(body.get("challenge_id") or ""), body.get("code"))
    return await _session_response(engine, settings, actor, user_id)


@router.post("/auth/logout", status_code=204)
async def logout(engine: EngineDep, settings: SettingsDep, actor: OptionalActorDep) -> Response:
    if actor is not None:
        await revoke_session(engine, actor.session_id)
    response = Response(status_code=204)
    clear_session_cookie(response, settings)
    return response


@router.get("/auth/me")
async def me(engine: EngineDep, actor: ActorDep) -> dict[str, Any]:
    return await build_me(engine, actor)


@router.post("/sample/session")
async def sample_session(
    request: Request, engine: EngineDep, settings: SettingsDep, actor: OptionalActorDep
) -> JSONResponse:
    token = await start_sample_session(engine, settings, client_ip(request))
    if actor is not None:
        await revoke_session(engine, actor.session_id)
    new_actor = await resolve_session(engine, token)
    assert new_actor is not None
    response = JSONResponse(await build_me(engine, new_actor))
    set_session_cookie(response, token, settings)
    return response
