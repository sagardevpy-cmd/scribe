"""Issue and read canonical documents. Issuing reads posted data and writes only document/rendering/artifact/audit
rows: it never creates a business event, journal, allocation or advance recovery."""

from __future__ import annotations

import asyncio
import uuid
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.artifacts import LocalArtifactStore
from app.context import WorkspaceContext, audit, workspace_transaction
from app.db import execute, fetch_all, fetch_one, jsonb
from app.documents import snapshots
from app.documents.labels import LANGUAGES
from app.documents.render import render_pdf, renderer_version
from app.domain.values import iso_z, today_kolkata
from app.errors import conflict, forbidden, not_found, validation
from app.identity import Actor

DOC_TYPES = ("lot_patti", "farmer_daily_patti", "buyer_statement")
SERIAL_PREFIX = {"lot_patti": "P-", "farmer_daily_patti": "D-", "buyer_statement": "S-"}
READ_CAPS = frozenset({"view_reports", "settle", "record_payments"})


def require_document_access(ctx: WorkspaceContext) -> None:
    if not (ctx.capabilities & READ_CAPS):
        raise forbidden()


def _parse_request(body: dict[str, Any]) -> tuple[str, UUID, date | None, str | None]:
    errors: dict[str, str] = {}
    unknown = set(body) - {"type", "subject_id", "date", "language"}
    for k in unknown:
        errors[k] = "Unknown field."
    doc_type = body.get("type")
    if doc_type not in DOC_TYPES:
        errors["type"] = "Use lot_patti, farmer_daily_patti or buyer_statement."
    subject_id: UUID | None = None
    try:
        subject_id = UUID(str(body.get("subject_id")))
    except ValueError:
        errors["subject_id"] = "Choose the lot or party."
    day: date | None = None
    if body.get("date") is not None:
        try:
            day = date.fromisoformat(str(body["date"]))
        except ValueError:
            errors["date"] = "Use YYYY-MM-DD."
    language = body.get("language")
    if language is not None and language not in LANGUAGES:
        errors["language"] = "Use one of hi, en, te, ta, mr, pa, bn."
    if errors:
        raise validation(errors)
    assert subject_id is not None and isinstance(doc_type, str)
    if doc_type == "lot_patti" and day is not None:
        raise validation({"date": "A lot patti covers the whole lot; omit date."})
    if day is not None and day > today_kolkata():
        raise validation({"date": "The date cannot be in the future."})
    return doc_type, subject_id, day, language


async def _build(conn: AsyncConnection, ws: UUID, doc_type: str, subject_id: UUID, day: date | None):
    if doc_type == "lot_patti":
        snap, events = await snapshots.lot_patti_snapshot(conn, ws, subject_id)
        return snap, events, "lot", None, f"lot_patti:{subject_id}"
    assert day is not None
    if doc_type == "farmer_daily_patti":
        snap, events = await snapshots.farmer_daily_snapshot(conn, ws, subject_id, day)
    else:
        snap, events = await snapshots.buyer_statement_snapshot(conn, ws, subject_id, day)
    return snap, events, "party", day, f"{doc_type}:{subject_id}:{day.isoformat()}"


async def _next_serial(conn: AsyncConnection, ws: UUID, doc_type: str) -> str:
    await execute(
        conn,
        "INSERT INTO document_counter (workspace_id, doc_type, next_value) VALUES (:ws, :t, 1) ON CONFLICT DO NOTHING",
        {"ws": ws, "t": doc_type},
    )
    row = await fetch_one(
        conn,
        "UPDATE document_counter SET next_value = next_value + 1 WHERE workspace_id = :ws AND doc_type = :t "
        "RETURNING next_value - 1 AS n",
        {"ws": ws, "t": doc_type},
    )
    assert row is not None
    return f"{SERIAL_PREFIX[doc_type]}{row['n']:04d}"


def _subject(doc: dict[str, Any]) -> dict[str, Any]:
    snap = doc["source_snapshot"]
    if doc["doc_type"] == "lot_patti":
        return {
            "type": "lot",
            "id": str(doc["subject_id"]),
            "ref": snap["lot"]["ref"],
            "label": f"{snap['lot']['ref']} · {snap['farmer']['name']} · {snap['lot']['crop']}",
            "date": None,
        }
    party = snap["farmer"] if doc["doc_type"] == "farmer_daily_patti" else snap["buyer"]
    return {
        "type": "party",
        "id": str(doc["subject_id"]),
        "ref": party["ref"],
        "label": f"{party['ref']} · {party['name']}",
        "date": doc["subject_date"].isoformat() if doc["subject_date"] else None,
    }


def wire(doc: dict[str, Any], language: str, renderings: list[str]) -> dict[str, Any]:
    snap = doc["source_snapshot"]
    status = None
    if doc["doc_type"] == "lot_patti":
        status = "open" if snap["lot"]["open"] else "closed"
    elif doc["doc_type"] == "farmer_daily_patti":
        status = "open_lots" if snap["has_open_lots"] else "complete"
    return {
        "id": str(doc["id"]),
        "serial": doc["serial"],
        "type": doc["doc_type"],
        "revision": doc["revision"],
        "predecessor_id": str(doc["predecessor_id"]) if doc["predecessor_id"] else None,
        "subject": _subject(doc),
        "language": language,
        "languages_rendered": sorted(renderings),
        "status": status,
        "settlement_status": snap.get("settlement_status"),
        "totals": snap.get("totals"),
        "created_at": iso_z(doc["created_at"]),
        "source_hash": doc["source_hash"],
        "source_event_count": len(doc["source_event_ids"]),
        "download_url": f"/api/documents/{doc['id']}/pdf?language={language}",
    }


async def _renderings(conn: AsyncConnection, document_id: UUID) -> list[str]:
    rows = await fetch_all(conn, "SELECT language FROM document_rendering WHERE document_id = :d", {"d": document_id})
    return [r["language"] for r in rows]


async def _ensure_rendering(
    engine: AsyncEngine, store: LocalArtifactStore, actor: Actor, ws: UUID, doc: dict[str, Any], language: str
) -> None:
    async with workspace_transaction(engine, actor, ws) as (conn, _):
        if await fetch_one(
            conn,
            "SELECT id FROM document_rendering WHERE document_id = :d AND language = :l",
            {"d": doc["id"], "l": language},
        ):
            return
    # PDF work happens outside any database transaction.
    pdf = await asyncio.to_thread(
        render_pdf,
        doc["source_snapshot"],
        language=language,
        serial=doc["serial"],
        revision=doc["revision"],
        source_hash=doc["source_hash"],
        issued_on=doc["created_at"].astimezone(today_tz()).date().isoformat(),
    )
    async with workspace_transaction(engine, actor, ws) as (conn, ctx):
        await execute(
            conn,
            "SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))",
            {"k": f"doc-render:{doc['id']}:{language}"},
        )
        if await fetch_one(
            conn,
            "SELECT id FROM document_rendering WHERE document_id = :d AND language = :l",
            {"d": doc["id"], "l": language},
        ):
            return
        art = await store.put(conn, ws, pdf, "application/pdf", created_by=actor.user_id)
        await execute(
            conn,
            """
            INSERT INTO document_rendering (workspace_id, id, document_id, language, artifact_id, sha256, renderer)
            VALUES (:ws, :id, :d, :l, :a, :sha, :r)
            """,
            {
                "ws": ws,
                "id": uuid.uuid4(),
                "d": doc["id"],
                "l": language,
                "a": art["id"],
                "sha": art["sha256"],
                "r": renderer_version(),
            },
        )
        await audit(
            conn,
            ctx,
            actor.user_id,
            "document.rendered",
            "document",
            doc["id"],
            after={"language": language, "sha256": art["sha256"]},
        )


def today_tz():
    from app.domain.values import KOLKATA

    return KOLKATA


async def issue_statement(
    engine: AsyncEngine, store: LocalArtifactStore, actor: Actor, ws: UUID, body: dict[str, Any]
) -> tuple[dict[str, Any], bool]:
    """Returns (document, created). Same posted snapshot -> same revision (no new row); changed -> new revision."""
    doc_type, subject_id, day, language = _parse_request(body)
    created = False
    async with workspace_transaction(engine, actor, ws) as (conn, ctx):
        require_document_access(ctx)
        if doc_type != "lot_patti" and day is None:
            day = today_kolkata()
        snap, events, subject_type, subject_date, key = await _build(conn, ws, doc_type, subject_id, day)
        source_hash = snapshots.canonical_hash(snap)
        if language is None:
            row = await fetch_one(conn, "SELECT preferred_language FROM workspace WHERE id = :ws", {"ws": ws})
            language = row["preferred_language"] if row else "en"
        await execute(conn, "SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))", {"k": f"doc:{ws}:{key}"})
        latest = await fetch_one(
            conn,
            "SELECT * FROM document WHERE logical_key = :k ORDER BY revision DESC LIMIT 1",
            {"k": key},
        )
        if latest is not None and latest["source_hash"] == source_hash:
            doc = latest
        else:
            serial = latest["serial"] if latest else await _next_serial(conn, ws, doc_type)
            revision = latest["revision"] + 1 if latest else 1
            doc_id = uuid.uuid4()
            unique_events = sorted({str(e) for e in events})
            await execute(
                conn,
                """
                INSERT INTO document (workspace_id, id, doc_type, serial, logical_key, subject_type, subject_id,
                                      subject_date, revision, predecessor_id, source_snapshot, source_hash,
                                      source_event_ids, created_by)
                VALUES (:ws, :id, :t, :serial, :k, :st, :sid, :sd, :rev, :pred, CAST(:snap AS jsonb), :h,
                        CAST(:events AS uuid[]), :by)
                """,
                {
                    "ws": ws,
                    "id": doc_id,
                    "t": doc_type,
                    "serial": serial,
                    "k": key,
                    "st": subject_type,
                    "sid": subject_id,
                    "sd": subject_date,
                    "rev": revision,
                    "pred": latest["id"] if latest else None,
                    "snap": jsonb(snap),
                    "h": source_hash,
                    "events": "{" + ",".join(unique_events) + "}",
                    "by": actor.user_id,
                },
            )
            await audit(
                conn,
                ctx,
                actor.user_id,
                "document.issued",
                "document",
                doc_id,
                after={"serial": serial, "revision": revision, "source_hash": source_hash},
            )
            doc = await fetch_one(conn, "SELECT * FROM document WHERE id = :id", {"id": doc_id})
            assert doc is not None
            created = True
    await _ensure_rendering(engine, store, actor, ws, doc, language)
    async with workspace_transaction(engine, actor, ws) as (conn, _):
        return wire(doc, language, await _renderings(conn, doc["id"])), created


async def get_document(engine: AsyncEngine, actor: Actor, ws: UUID, doc_id: UUID, language: str | None) -> dict:
    async with workspace_transaction(engine, actor, ws) as (conn, ctx):
        require_document_access(ctx)
        doc = await fetch_one(conn, "SELECT * FROM document WHERE id = :id", {"id": doc_id})
        if doc is None:
            raise not_found("Document")
        renderings = await _renderings(conn, doc_id)
        lang = language or (renderings[0] if renderings else "en")
        out = wire(doc, lang, renderings)
        revs = await fetch_all(
            conn,
            "SELECT id, revision, source_hash, created_at FROM document WHERE logical_key = :k ORDER BY revision",
            {"k": doc["logical_key"]},
        )
        out["revisions"] = [
            {
                "id": str(r["id"]),
                "revision": r["revision"],
                "source_hash": r["source_hash"],
                "created_at": iso_z(r["created_at"]),
            }
            for r in revs
        ]
        out["snapshot"] = doc["source_snapshot"]
        return out


async def list_documents(
    engine: AsyncEngine, actor: Actor, ws: UUID, subject_id: UUID | None, doc_type: str | None
) -> dict:
    async with workspace_transaction(engine, actor, ws) as (conn, ctx):
        require_document_access(ctx)
        where, params = ["TRUE"], {}
        if subject_id:
            where.append("subject_id = :sid")
            params["sid"] = subject_id
        if doc_type:
            where.append("doc_type = :t")
            params["t"] = doc_type
        rows = await fetch_all(
            conn,
            f"SELECT * FROM document WHERE {' AND '.join(where)} ORDER BY created_at DESC, revision DESC LIMIT 200",
            params,
        )
        items = []
        for d in rows:
            renderings = await _renderings(conn, d["id"])
            items.append(wire(d, renderings[0] if renderings else "en", renderings))
        return {"items": items}


async def document_pdf(
    engine: AsyncEngine, store: LocalArtifactStore, actor: Actor, ws: UUID, doc_id: UUID, language: str | None
) -> tuple[bytes, dict[str, Any]]:
    if language is not None and language not in LANGUAGES:
        raise validation({"language": "Use one of hi, en, te, ta, mr, pa, bn."})
    async with workspace_transaction(engine, actor, ws) as (conn, ctx):
        require_document_access(ctx)
        doc = await fetch_one(conn, "SELECT * FROM document WHERE id = :id", {"id": doc_id})
        if doc is None:
            raise not_found("Document")
        renderings = await _renderings(conn, doc_id)
    lang = language or (renderings[0] if renderings else None)
    if lang is None:
        raise conflict("document_not_rendered", "This document has no rendered PDF yet.")
    if lang not in renderings:
        # Rendering another language from the same immutable snapshot is a read; it never changes the revision.
        await _ensure_rendering(engine, store, actor, ws, doc, lang)
    async with workspace_transaction(engine, actor, ws) as (conn, ctx):
        row = await fetch_one(
            conn,
            "SELECT artifact_id FROM document_rendering WHERE document_id = :d AND language = :l",
            {"d": doc_id, "l": lang},
        )
        if row is None:
            raise not_found("Document")
        _, data = await store.get(conn, row["artifact_id"])
        await audit(conn, ctx, actor.user_id, "document.downloaded", "document", doc_id, after={"language": lang})
    return data, {**doc, "language": lang}
