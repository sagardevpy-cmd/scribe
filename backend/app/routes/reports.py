from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Query, Response

from app.context import audit, workspace_transaction
from app.deps import ActorDep, EngineDep, WorkspaceDep
from app.documents import reports
from app.domain.values import today_kolkata
from app.errors import not_found, validation

router = APIRouter(prefix="/api")

MAX_RANGE_DAYS = 366


def _date(value: str | None, field: str) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise validation({field: "Use YYYY-MM-DD."}) from exc


@router.get("/reports/{report}")
async def get_report(
    report: str,
    engine: EngineDep,
    actor: ActorDep,
    workspace_id: WorkspaceDep,
    date_: str | None = Query(None, alias="date"),
    from_: str | None = Query(None, alias="from"),
    status: str | None = Query(None),
) -> dict:
    if report not in reports.REPORTS:
        raise not_found("Report")
    d = _date(date_, "date") or today_kolkata()
    start = _date(from_, "from")
    if start is not None and (start > d or (d - start).days > MAX_RANGE_DAYS):
        raise validation({"from": "Choose a start date on or before the end date, within one year."})
    if status is not None and status not in ("intake_pending", "open", "ready_to_close", "closed"):
        raise validation({"status": "Unknown lot status."})
    async with workspace_transaction(engine, actor, workspace_id, capability="view_reports") as (conn, _):
        out = await reports.build_report(conn, report, d, start, status)
        out["excludes_drafts"] = True
        return out


@router.get("/exports/{export_name}")
async def get_export(
    export_name: str,
    engine: EngineDep,
    actor: ActorDep,
    workspace_id: WorkspaceDep,
    from_: str | None = Query(None, alias="from"),
    to: str | None = Query(None),
) -> Response:
    name = export_name.removesuffix(".csv")
    if name not in reports.EXPORTS:
        raise not_found("Export")
    end = _date(to, "to") or today_kolkata()
    start = _date(from_, "from") or end
    if start > end or (end - start).days > MAX_RANGE_DAYS:
        raise validation({"from": "Choose a start date on or before the end date, within one year."})
    async with workspace_transaction(engine, actor, workspace_id, capability="view_reports") as (conn, ctx):
        header, rows = await reports.build_export(conn, name, start, end)
        await audit(
            conn,
            ctx,
            actor.user_id,
            "export.downloaded",
            "export",
            None,
            after={"export": name, "from": start.isoformat(), "to": end.isoformat(), "rows": len(rows)},
        )
    body = reports.to_csv(header, rows)
    filename = f"{name}-{start.isoformat()}-{end.isoformat()}.csv"
    return Response(
        content=body.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "private, no-store"},
    )
