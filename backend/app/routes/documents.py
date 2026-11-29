from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Query, Request, Response

from app.deps import ActorDep, EngineDep, WorkspaceDep, as_uuid
from app.documents import delivery, service
from app.domain import drafts
from app.errors import validation

router = APIRouter(prefix="/api")


@router.post("/statements")
async def issue_statement(
    request: Request,
    response: Response,
    engine: EngineDep,
    actor: ActorDep,
    workspace_id: WorkspaceDep,
    body: dict[str, Any] = Body(...),
) -> dict:
    doc, created = await service.issue_statement(engine, request.app.state.artifacts, actor, workspace_id, body)
    response.status_code = 201 if created else 200
    return doc


@router.get("/documents")
async def list_documents(
    engine: EngineDep,
    actor: ActorDep,
    workspace_id: WorkspaceDep,
    subject_id: str | None = Query(None),
    type: str | None = Query(None),
) -> dict:
    if type is not None and type not in service.DOC_TYPES:
        raise validation({"type": "Use lot_patti, farmer_daily_patti or buyer_statement."})
    sid = as_uuid(subject_id, "Subject") if subject_id else None
    return await service.list_documents(engine, actor, workspace_id, sid, type)


@router.get("/documents/{document_id}")
async def get_document(
    document_id: str,
    engine: EngineDep,
    actor: ActorDep,
    workspace_id: WorkspaceDep,
    language: str | None = Query(None),
) -> dict:
    return await service.get_document(engine, actor, workspace_id, as_uuid(document_id, "Document"), language)


@router.get("/documents/{document_id}/pdf")
async def document_pdf(
    document_id: str,
    request: Request,
    engine: EngineDep,
    actor: ActorDep,
    workspace_id: WorkspaceDep,
    language: str | None = Query(None),
) -> Response:
    data, doc = await service.document_pdf(
        engine, request.app.state.artifacts, actor, workspace_id, as_uuid(document_id, "Document"), language
    )
    filename = f"{doc['serial']}-r{doc['revision']}-{doc['language']}.pdf"
    return Response(
        content=data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/documents/{document_id}/delivery-drafts", status_code=201)
async def delivery_draft(
    document_id: str,
    engine: EngineDep,
    actor: ActorDep,
    workspace_id: WorkspaceDep,
    body: dict[str, Any] = Body(...),
) -> dict:
    doc_id = as_uuid(document_id, "Document")
    await service.get_document(engine, actor, workspace_id, doc_id, None)
    return await drafts.create_draft(engine, actor, workspace_id, delivery.KIND, {**body, "document_id": str(doc_id)})
