from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, Form, Request, UploadFile

from app.deps import ActorDep, EngineDep, WorkspaceDep, as_uuid
from app.errors import AppError, validation
from app.voice.ingest import SourceEnvelope, ingest_source
from app.voice.media import MAX_AUDIO_BYTES
from app.voice.queries import job_status
from app.voice.samples import SAMPLE_UTTERANCES, list_samples

router = APIRouter(prefix="/api")


@router.post("/messages/audio", status_code=202)
async def post_audio(
    request: Request,
    engine: EngineDep,
    actor: ActorDep,
    workspace_id: WorkspaceDep,
    file: UploadFile,
    client_request_id: Annotated[str, Form(max_length=200)],
    reply_to_draft_id: Annotated[str | None, Form()] = None,
) -> dict:
    data = await file.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise AppError(
            413,
            "audio_too_large",
            "This recording is too large. Please send a shorter note (30 seconds or less).",
            {"max_bytes": MAX_AUDIO_BYTES},
        )
    env = SourceEnvelope(
        channel="web",
        kind="audio",
        client_request_id=client_request_id,
        audio=data,
        reply_to_draft_id=as_uuid(reply_to_draft_id, "Draft") if reply_to_draft_id else None,
    )
    return await ingest_source(engine, request.app.state.artifacts, actor, workspace_id, env)


@router.post("/messages/text", status_code=202)
async def post_text(
    request: Request, engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(...)
) -> dict:
    allowed = {"client_request_id", "text", "reply_to_draft_id"}
    errors = {k: "Unknown field." for k in body if k not in allowed}
    crid, text, reply = body.get("client_request_id"), body.get("text"), body.get("reply_to_draft_id")
    if not isinstance(crid, str):
        errors["client_request_id"] = "Required."
    if not isinstance(text, str):
        errors["text"] = "Type the entry."
    if reply is not None and not isinstance(reply, str):
        errors["reply_to_draft_id"] = "Must be a draft id."
    if errors:
        raise validation(errors)
    env = SourceEnvelope(
        channel="web",
        kind="text",
        client_request_id=crid,
        text=text,
        reply_to_draft_id=as_uuid(reply, "Draft") if reply else None,
    )
    return await ingest_source(engine, request.app.state.artifacts, actor, workspace_id, env)


@router.get("/messages/samples")
async def get_samples(actor: ActorDep) -> dict:
    return {"items": list_samples()}


@router.post("/messages/sample", status_code=202)
async def post_sample(
    request: Request, engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep, body: dict[str, Any] = Body(...)
) -> dict:
    allowed = {"client_request_id", "sample_id"}
    errors = {k: "Unknown field." for k in body if k not in allowed}
    crid, sample_id = body.get("client_request_id"), body.get("sample_id")
    if not isinstance(crid, str):
        errors["client_request_id"] = "Required."
    if not isinstance(sample_id, str) or sample_id not in SAMPLE_UTTERANCES:
        errors["sample_id"] = "Choose one of the listed samples."
    if errors:
        raise validation(errors)
    assert isinstance(sample_id, str)
    env = SourceEnvelope(
        channel="sample", kind="text", client_request_id=crid, text=SAMPLE_UTTERANCES[sample_id]["text"]
    )
    return await ingest_source(engine, request.app.state.artifacts, actor, workspace_id, env)


@router.get("/jobs/{job_id}")
async def get_job(job_id: str, engine: EngineDep, actor: ActorDep, workspace_id: WorkspaceDep) -> dict:
    return await job_status(engine, actor, workspace_id, as_uuid(job_id, "Job"))
