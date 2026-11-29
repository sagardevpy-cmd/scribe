from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Request, Response
from fastapi.responses import JSONResponse

from app.deps import ActorDep, EngineDep, OptionalActorDep, SettingsDep, SmsDep, client_ip
from app.domain.account import build_me, start_sample_session
from app.domain.values import iso_z
from app.errors import validation
from app.identity import create_session, request_otp, resolve_session, revoke_session, verify_otp
from app.security import clear_session_cookie, set_session_cookie

router = APIRouter(prefix="/api")


@router.post("/auth/otp/request", status_code=202)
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


@router.post("/auth/otp/verify")
async def otp_verify(
    engine: EngineDep, settings: SettingsDep, sms: SmsDep, actor: OptionalActorDep, body: dict[str, Any] = Body(...)
) -> JSONResponse:
    user_id = await verify_otp(engine, settings, sms, str(body.get("challenge_id") or ""), body.get("code"))
    if actor is not None:
        await revoke_session(engine, actor.session_id)
    async with engine.begin() as conn:
        token = await create_session(conn, settings, user_id)
    new_actor = await resolve_session(engine, token)
    assert new_actor is not None
    response = JSONResponse(await build_me(engine, new_actor))
    set_session_cookie(response, token, settings)
    return response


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
