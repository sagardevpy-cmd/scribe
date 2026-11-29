"""Snapshot -> HTML (Jinja2) -> PDF (WeasyPrint: Pango + HarfBuzz shaping, embedded subset fonts).

Rendering is pure: same snapshot + language + document identity gives the same text content. It never touches the
database."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from app.documents.labels import labels_for
from app.documents.money import format_inr, format_qty

TEMPLATES = Path(__file__).resolve().parent / "templates"


@lru_cache(maxsize=1)
def _env() -> Environment:
    return Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html"]))


def renderer_version() -> str:
    import weasyprint

    return f"weasyprint-{weasyprint.__version__}"


def _party_name(p: dict[str, Any]) -> str:
    name = p["name"]
    if p.get("original_script_name") and p["original_script_name"] != name:
        name = f"{name} ({p['original_script_name']})"
    return f"{p['ref']} · {name}"


def _mode(L: dict[str, str], mode: str) -> str:
    return L.get(f"mode_{mode}", mode)


def _sales_section(L: dict[str, str], sales: list[dict[str, Any]], *, with_lot: bool, with_buyer: bool) -> dict:
    headers = [L["date"]]
    if with_lot:
        headers.append(L["lot"])
    if with_buyer:
        headers.append(L["buyer"])
    headers += [L["qty"], L["rate"], L["gross"], L["farmer_commission"], L["buyer_fee"]]
    rows = []
    for s in sales:
        row = [s["date"]]
        if with_lot:
            row.append(f"{s['lot_ref']} · {s['crop']}")
        if with_buyer:
            row.append(f"{s['buyer']['ref']} · {s['buyer']['name']}")
        row += [
            f"{format_qty(s['quantity'])} {s['unit']}",
            format_inr(int(round_rate_paise(s["rate_rupees"]))),
            format_inr(s["gross_paise"]) + (" *" if s["deal_mode"] == "fee_only" else ""),
            format_inr(s["farmer_fee_paise"]),
            format_inr(s["buyer_fee_paise"]),
        ]
        rows.append(row)
    first_num = len(headers) - 5
    return {
        "title": L["sales"],
        "headers": headers,
        "rows": rows,
        "numeric": set(range(first_num, len(headers))),
        "totals": [],
        "notes": [],
    }


def round_rate_paise(rate_rupees: str) -> int:
    whole, _, frac = rate_rupees.partition(".")
    frac = (frac + "00")[:2]
    return int(whole) * 100 + int(frac)


def _lot_patti(snap: dict[str, Any], L: dict[str, str]) -> dict[str, Any]:
    lot, t, q = snap["lot"], snap["totals"], snap["quantities"]
    farmer = snap["farmer"]
    title = L["title_brokerage"] if snap.get("fee_only") else L["title_lot_patti"]
    meta = [
        (L["farmer"], _party_name(farmer)),
        (L["locality"], farmer.get("locality") or "—"),
        (L["lot"], lot["ref"]),
        (L["crop"], f"{lot['crop']} ({lot['unit']})"),
    ]
    if snap["settlement_status"] == "finalised" and not lot["open"]:
        banner, cls = L["status_finalised"], "done"
    elif lot["open"]:
        banner, cls = L["status_open"], "open"
        if snap["settlement_status"] != "finalised":
            banner = f"{banner} · {L['status_provisional']}"
    else:
        banner, cls = L["status_provisional"], "open"
    qty = {
        "title": L["quantity_movements"],
        "headers": [L["received"], L["sold"], L["returned"], L["remaining"]],
        "rows": [
            [format_qty(q["received"]), format_qty(q["sold"]), format_qty(q["returned"]), format_qty(q["remaining"])]
        ],
        "numeric": {0, 1, 2, 3},
        "totals": [],
        "notes": [f"± {format_qty(q['adjustment'])}"] if q.get("adjustment", "0") != "0" else [],
    }
    sales = _sales_section(L, snap["sales"], with_lot=False, with_buyer=True)
    totals = [
        (L["gross_total"], format_inr(t["gross_paise"]), True),
        (L["farmer_commission"], "- " + format_inr(t["farmer_commission_paise"]), False),
        (L["labour"], "- " + format_inr(t["labour_paise"]), False),
        (L["transport"], "- " + format_inr(t["transport_paise"]), False),
        (L["advance_recovered"], "- " + format_inr(t["advance_recovered_paise"]), False),
        (L["net_payable"], format_inr(t["net_payable_paise"]), True),
        (L["prior_payouts"], "- " + format_inr(t["prior_payouts_paise"]), False),
        (L["remaining_payable"], format_inr(t["remaining_payable_paise"]), True),
    ]
    if snap.get("fee_only"):
        # Brokerage statement: only the broker's fees; produce value is informational and settled directly.
        totals = [
            (L["trade_value"] + " *", format_inr(t["fee_only_gross_paise"]), False),
            (L["farmer_commission"], format_inr(t["fee_only_farmer_fee_paise"]), True),
            (L["buyer_fee"], format_inr(t["buyer_fee_paise"]), True),
        ]
    summary = {"title": L["deductions"], "headers": [], "rows": [], "numeric": set(), "totals": totals, "notes": []}
    if int(t["buyer_fee_paise"]) and not snap.get("fee_only"):
        summary["notes"].append(f"{L['buyer_fee']}: {format_inr(t['buyer_fee_paise'])} — {L['buyer_fee_note']}")
    account = {
        "title": f"{L['farmer']} · {farmer['ref']}",
        "headers": [],
        "rows": [],
        "numeric": set(),
        "totals": [
            (L["farmer_payable_balance"], format_inr(t["farmer_account_payable_paise"]), True),
            (L["advance_outstanding"], format_inr(t["farmer_account_advance_paise"]), False),
            *(
                [(L["fees_due"], format_inr(t.get("farmer_account_fee_due_paise", "0")), True)]
                if snap.get("fee_only")
                else []
            ),
        ],
        "notes": [],
    }
    notes = []
    if int(t["fee_only_gross_paise"]):
        notes.append(f"* {L['fee_only_note']} ({format_inr(t['fee_only_gross_paise'])})")
    sections = [qty, sales, summary, account]
    if snap["payouts"]:
        sections.append(
            {
                "title": L["payouts"],
                "headers": [L["date"], L["mode"], L["amount"]],
                "rows": [[p["date"], _mode(L, p["mode"]), format_inr(p["amount_paise"])] for p in snap["payouts"]],
                "numeric": {2},
                "totals": [],
                "notes": [],
            }
        )
    return {"title": title, "meta": meta, "banner": banner, "banner_class": cls, "sections": sections, "notes": notes}


def _merged_section(snap: dict[str, Any], L: dict[str, str], key: str) -> list[dict[str, Any]]:
    sources = snap.get("merged_sources") or []
    if not sources:
        return []
    return [
        {
            "title": L["merged_accounts"],
            "headers": [L["farmer"] if key != "buyer_receivable_paise" else L["buyer"], L["amount"]],
            "rows": [[f"{m['ref']} · {m['name']}", format_inr(m["closing"][key])] for m in sources],
            "numeric": {1},
            "totals": [(L["combined_total"], format_inr(snap["combined_closing"][key]), True)],
            "notes": [],
        }
    ]


def _daily(snap: dict[str, Any], L: dict[str, str]) -> dict[str, Any]:
    t, c = snap["totals"], snap["closing"]
    title = L["title_daily_open"] if snap["has_open_lots"] else L["title_daily_patti"]
    meta = [
        (L["farmer"], _party_name(snap["farmer"])),
        (L["locality"], snap["farmer"].get("locality") or "—"),
        (L["business_date"], snap["date"]),
    ]
    lots = {
        "title": L["lots"],
        "headers": [L["lot"], L["crop"], L["received"], L["sold"], L["remaining"], ""],
        "rows": [
            [
                lot["ref"],
                lot["crop"],
                format_qty(lot["quantities"]["received"]),
                format_qty(lot["quantities"]["sold"]),
                format_qty(lot["quantities"]["remaining"]),
                L["status_open"] if lot["open"] else L["status_finalised"],
            ]
            for lot in snap["lots"]
        ],
        "numeric": {2, 3, 4},
        "totals": [],
        "notes": [],
    }
    sales = _sales_section(L, snap["sales"], with_lot=True, with_buyer=True)
    settlements = {
        "title": L["settlements"],
        "headers": [
            L["lot"],
            L["gross"],
            L["farmer_commission"],
            L["labour"],
            L["transport"],
            L["advance_recovered"],
            L["net_payable"],
        ],
        "rows": [
            [
                s["lot_ref"] or "—",
                format_inr(s["gross_paise"]),
                format_inr(s["farmer_commission_paise"]),
                format_inr(s["labour_paise"]),
                format_inr(s["transport_paise"]),
                format_inr(s["advance_recovered_paise"]),
                format_inr(s["net_payable_paise"]),
            ]
            for s in snap["settlements"]
        ],
        "numeric": {1, 2, 3, 4, 5, 6},
        "totals": [],
        "notes": [],
    }
    payouts = {
        "title": L["payouts"],
        "headers": [L["mode"], L["amount"]],
        "rows": [[_mode(L, p["mode"]), format_inr(p["amount_paise"])] for p in snap["payouts"]],
        "numeric": {1},
        "totals": [
            (L["gross_total"], format_inr(t["gross_paise"]), False),
            (L["farmer_commission"], format_inr(t["farmer_commission_paise"]), False),
            (L["advance_recovered"], format_inr(t["advance_recovered_paise"]), False),
            (L["net_payable"], format_inr(t["settled_net_paise"]), False),
            (L["payouts"], format_inr(t["paid_today_paise"]), False),
            (L["farmer_payable_balance"], format_inr(c["farmer_payable_paise"]), True),
            (L["advance_outstanding"], format_inr(c["farmer_advance_paise"]), True),
        ],
        "notes": [],
    }
    banner = L["status_open"] if snap["has_open_lots"] else None
    return {
        "title": title,
        "meta": meta,
        "banner": banner,
        "banner_class": "open",
        "sections": [lots, sales, settlements, payouts, *_merged_section(snap, L, "farmer_payable_paise")],
        "notes": [],
    }


def _buyer(snap: dict[str, Any], L: dict[str, str]) -> dict[str, Any]:
    t, o, c = snap["totals"], snap["opening"], snap["closing"]
    meta = [(L["buyer"], _party_name(snap["buyer"])), (L["business_date"], snap["date"])]
    sales = _sales_section(L, snap["sales"], with_lot=True, with_buyer=False)
    collections = {
        "title": L["collections"],
        "headers": [L["mode"], L["amount"]],
        "rows": [[_mode(L, x["mode"]), format_inr(x["amount_paise"])] for x in snap["collections"]],
        "numeric": {1},
        "totals": [
            (L["opening_due"], format_inr(o["buyer_receivable_paise"]), False),
            (L["gross_total"], format_inr(t["gross_paise"]), False),
            (L["buyer_fee"], format_inr(t["buyer_fee_paise"]), False),
            (L["labour"], format_inr(t["buyer_labour_paise"]), False),
            (L["transport"], format_inr(t["buyer_transport_paise"]), False),
            (L["collections"], "- " + format_inr(t["collected_paise"]), False),
            (L["closing_due"], format_inr(c["buyer_receivable_paise"]), True),
            (L["party_credit"], format_inr(c["party_credit_paise"]), False),
            (L["fees_due"], format_inr(c.get("fee_receivable_paise", "0")), False),
        ],
        "notes": [f"* {L['fee_only_note']}"] if any(x["deal_mode"] == "fee_only" for x in snap["sales"]) else [],
    }
    return {
        "title": L["title_buyer_statement"],
        "meta": meta,
        "banner": None,
        "banner_class": "",
        "sections": [sales, collections, *_merged_section(snap, L, "buyer_receivable_paise")],
        "notes": [],
    }


BUILDERS = {"lot_patti": _lot_patti, "farmer_daily_patti": _daily, "buyer_statement": _buyer}


def render_html(
    snapshot: dict[str, Any], *, language: str, serial: str, revision: int, source_hash: str, issued_on: str
) -> str:
    L = labels_for(language)
    view = BUILDERS[snapshot["type"]](snapshot, L)
    view["meta"] = [(L["serial"], f"{serial} / {L['revision']} {revision}"), (L["issued"], issued_on), *view["meta"]]
    return (
        _env()
        .get_template("statement.html")
        .render(
            lang=language,
            labels=L,
            business=snapshot["business"],
            serial=serial,
            revision=revision,
            supersedes=revision > 1,
            source_hash=source_hash,
            **view,
        )
    )


def render_pdf(snapshot: dict[str, Any], **kw: Any) -> bytes:
    from weasyprint import HTML

    html = render_html(snapshot, **kw)
    return HTML(string=html, base_url=str(TEMPLATES)).write_pdf()
