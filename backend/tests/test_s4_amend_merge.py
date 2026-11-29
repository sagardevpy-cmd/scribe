"""S4-09, S4-10, S4-15, D-07, D-08, D-10, D-15, I-10: amendments and owner-reviewed party merge."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from app.domain.values import today_kolkata
from tests.conftest import ApiClient, superuser_sql
from tests.test_s4_dayclose import add_staff, close_draft


async def opening(owner: ApiClient, party_id: str, kind: str, amount: str) -> dict[str, Any]:
    r = await owner.post(
        "/api/opening-balances/drafts",
        {
            "party_id": party_id,
            "kind": kind,
            "amount_paise": amount,
            "effective_date": (today_kolkata() - timedelta(days=30)).isoformat(),
            "source_note": "old khata",
        },
    )
    assert r.status_code == 201, r.text
    r = await owner.confirm(r.json())
    assert r.status_code == 200, r.text
    return r.json()["receipt"]


async def balances(c: ApiClient, party_id: str) -> dict[str, str]:
    return (await c.get(f"/api/parties/{party_id}/balances")).json()["balances"]


async def test_amendment_permissions(owner: ApiClient, client_factory: Any) -> None:
    buyer = await owner.create_party("Gupta", ["buyer"], locality="Azadpur")
    receipt = await opening(owner, buyer["id"], "buyer_receivable", "500000")
    body = {"target_id": receipt["id"], "replacement": {"amount_paise": "450000"}, "reason": "typo in khata"}
    for i, role in enumerate(("sales", "payments")):
        staff = await add_staff(owner, client_factory, f"+91981234011{i}", role)
        assert (await staff.post("/api/amendments/drafts", body)).status_code == 403
    trusted = await add_staff(owner, client_factory, "+919812340119", "trusted")
    r = await trusted.post("/api/amendments/drafts", body)
    assert r.status_code == 201, r.text
    draft = r.json()
    # Permission is rechecked at confirm: downgrade before confirming is denied.
    members = (await owner.get(f"/api/workspaces/{owner.ws}/memberships")).json()["items"]
    tid = next(m["membership_id"] for m in members if m["role_preset"] == "trusted")
    assert (await owner.patch(f"/api/memberships/{tid}", {"role_preset": "sales"})).status_code == 200
    assert (await trusted.confirm(draft)).status_code == 403
    assert (await owner.patch(f"/api/memberships/{tid}", {"role_preset": "trusted"})).status_code == 200
    r = await trusted.confirm(draft)
    assert r.status_code == 200, r.text
    assert (await balances(owner, buyer["id"]))["buyer_receivable_paise"] == "450000"
    # Exactly one logical owner notification, even if replayed.
    assert (await trusted.confirm(draft)).status_code == 200
    notes = (await owner.get("/api/notifications")).json()["items"]
    assert [n["kind"] for n in notes] == ["amendment"]
    assert (await owner.post(f"/api/notifications/{notes[0]['id']}/read")).json()["read_at"]
    assert (await owner.get("/api/notifications")).json()["unread_count"] == 0
    # Trusted staff do not receive the owner's inbox.
    assert (await trusted.get("/api/notifications")).json()["items"] == []


async def test_prior_period_amendment_preserves_original_and_closure(owner: ApiClient) -> None:
    farmer = await owner.create_party("Ramesh", ["farmer"], locality="Baldi")
    receipt = await opening(owner, farmer["id"], "farmer_payable", "200000")
    # Move the original into a closed earlier day.
    yday = today_kolkata() - timedelta(days=1)
    superuser_sql(
        "INSERT INTO business_day (workspace_id, id, local_date, status, closed_at, close_snapshot_hash) "
        "VALUES (%s, %s, %s, 'closed', now(), 'h0')",
        (owner.ws, uuid.uuid4(), yday),
    )
    superuser_sql("UPDATE business_event SET posting_date = %s WHERE id = %s", (yday, receipt["business_event_id"]))
    superuser_sql(
        "UPDATE journal SET posting_date = %s WHERE business_event_id = %s", (yday, receipt["business_event_id"])
    )
    original_journal = superuser_sql("SELECT id, posting_date FROM journal")[0]

    r = await owner.post(
        "/api/amendments/drafts",
        {"target_id": receipt["business_event_id"], "action": "reverse", "reason": "entered twice"},
    )
    assert r.status_code == 201, r.text
    p = r.json()["preview"]
    assert p["prior_period"] is True and p["posting_date"] == today_kolkata().isoformat()
    assert p["effective_date"] == (today_kolkata() - timedelta(days=30)).isoformat()
    assert any("not a refund" in e for e in p["effects"])
    r = await owner.confirm(r.json())
    assert r.status_code == 200, r.text
    assert (await balances(owner, farmer["id"]))["farmer_payable_paise"] == "0"
    # Original journal untouched, closure snapshot hash kept, day labelled.
    assert (
        superuser_sql("SELECT id, posting_date FROM journal WHERE id = %s", (original_journal[0],))[0]
        == original_journal
    )
    day = superuser_sql("SELECT status, close_snapshot_hash FROM business_day WHERE local_date = %s", (yday,))[0]
    assert day == ("closed_with_amendments", "h0")
    assert superuser_sql("SELECT count(*) FROM business_event WHERE kind = 'amendment'")[0][0] == 1
    assert superuser_sql("SELECT count(*) FROM business_event WHERE kind = 'opening_balance'")[0][0] == 1
    # No owner notification for the owner's own amendment; second amendment of the same record is refused.
    assert (await owner.get("/api/notifications")).json()["items"] == []
    r = await owner.post("/api/amendments/drafts", {"target_id": receipt["id"], "reason": "again"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_amended"


async def test_amendment_rejected_after_day_close_and_for_unsupported_kinds(owner: ApiClient) -> None:
    farmer = await owner.create_party("Kishan", ["farmer"], locality="Sonipat")
    lot = await owner.create_lot(farmer["id"])
    party_receipt = superuser_sql("SELECT id FROM confirmation_receipt WHERE kind = 'party_create'")[0][0]
    r = await owner.post("/api/amendments/drafts", {"target_id": str(party_receipt), "reason": "wrong"})
    assert r.status_code == 422 and "not available" in r.text
    buyer = await owner.create_party("Seth", ["buyer"], locality="Okhla")
    receipt = await opening(owner, buyer["id"], "buyer_receivable", "1000")
    draft = (await owner.post("/api/amendments/drafts", {"target_id": receipt["id"], "reason": "none owed"})).json()
    carry = (await owner.post(f"/api/lots/{lot['id']}/carry/drafts", {})).json()
    assert (await owner.confirm(carry)).status_code == 200
    close = await close_draft(owner)
    assert "pending_drafts" in close["preview"]["missing_fields"]
    assert (await owner.post(f"/api/drafts/{draft['id']}/cancel")).status_code == 200
    close = await close_draft(owner)
    assert (await owner.confirm(close)).status_code == 200
    draft = (await owner.post("/api/amendments/drafts", {"target_id": receipt["id"], "reason": "none owed"})).json()
    r = await owner.confirm(draft)
    assert r.status_code == 409 and r.json()["error"]["code"] == "day_closed"


async def test_arrival_quantity_correction_keeps_lot_identity(owner: ApiClient) -> None:
    farmer = await owner.create_party("Kishan", ["farmer"], locality="Sonipat")
    lot = await owner.create_lot(farmer["id"], quantity="40")
    receipt = superuser_sql("SELECT id FROM confirmation_receipt WHERE kind = 'lot_intake'")[0][0]
    r = await owner.post(
        "/api/amendments/drafts",
        {
            "target_kind": "lot_intake",
            "target_id": str(receipt),
            "replacement": {"quantity": "35"},
            "reason": "miscounted",
        },
    )
    assert r.status_code == 201, r.text
    p = r.json()["preview"]
    assert p["original"]["fields"]["quantity"] == "40" and p["replacement"]["fields"] == {"quantity": "35"}
    # Preview is simulated and rolled back: nothing changed yet.
    assert (await owner.get(f"/api/lots/{lot['id']}")).json()["available_quantity"] == "40"
    assert superuser_sql("SELECT count(*) FROM business_event")[0][0] == 2
    r = await owner.confirm(r.json())
    assert r.status_code == 200, r.text
    lot_now = (await owner.get(f"/api/lots/{lot['id']}")).json()
    assert lot_now["id"] == lot["id"] and lot_now["available_quantity"] == "35"
    assert lot_now["received_quantity"] == "35"
    kinds = sorted(k for (k,) in superuser_sql("SELECT kind FROM business_event"))
    assert kinds == ["amendment", "lot_arrival", "lot_intake", "party_create"]
    moves = sorted((m, str(q)) for m, q in superuser_sql("SELECT movement_type, quantity FROM quantity_movement"))
    assert moves == [("amend_out", "40.000"), ("received", "35.000"), ("received", "40.000")]
    # Labour per crate re-computed on the corrected quantity; reversal mirrors the original 200.00.
    assert (await balances(owner, farmer["id"]))["farmer_payable_paise"] == str(-35 * 500)


async def test_sale_correction_moves_debt_between_buyers(owner: ApiClient) -> None:
    farmer = await owner.create_party("Ramesh", ["farmer"], locality="Baldi")
    b1 = await owner.create_party("Gupta", ["buyer"], locality="Azadpur")
    b2 = await owner.create_party("Verma", ["buyer"], locality="Okhla")
    lot = await owner.create_lot(farmer["id"])
    r = await owner.post(
        "/api/sales/drafts",
        {"lot_id": lot["id"], "buyer_id": b1["id"], "quantity": "12", "rate_rupees": "340", "payment_mode": "credit"},
    )
    assert r.status_code == 201, r.text
    sale = (await owner.confirm(r.json())).json()["receipt"]
    assert (await balances(owner, b1["id"]))["buyer_receivable_paise"] == "408000"
    r = await owner.post(
        "/api/amendments/drafts",
        {
            "target_kind": "sale",
            "target_id": sale["id"],
            "replacement": {"buyer_id": b2["id"], "rate_rupees": "330"},
            "reason": "wrong buyer and rate",
        },
    )
    assert r.status_code == 201, r.text
    r = await owner.confirm(r.json())
    assert r.status_code == 200, r.text
    assert (await balances(owner, b1["id"]))["buyer_receivable_paise"] == "0"
    assert (await balances(owner, b2["id"]))["buyer_receivable_paise"] == "396000"
    assert (await owner.get(f"/api/lots/{lot['id']}")).json()["available_quantity"] == "28"
    assert superuser_sql("SELECT count(*) FROM sale")[0][0] == 2
    assert superuser_sql("SELECT count(*) FROM business_event WHERE kind = 'sale' AND draft_id IS NOT NULL")[0][0] == 1


async def test_prior_period_sale_correction_keeps_effective_date_and_is_atomic(owner: ApiClient) -> None:
    farmer = await owner.create_party("Ramesh", ["farmer"], locality="Baldi")
    b1 = await owner.create_party("Gupta", ["buyer"], locality="Azadpur")
    lot = await owner.create_lot(farmer["id"])
    r = await owner.post(
        "/api/sales/drafts",
        {"lot_id": lot["id"], "buyer_id": b1["id"], "quantity": "10", "rate_rupees": "100", "payment_mode": "credit"},
    )
    sale = (await owner.confirm(r.json())).json()["receipt"]
    yday = today_kolkata() - timedelta(days=1)
    ev = sale["business_event_id"]
    superuser_sql("UPDATE business_event SET effective_date = %s, posting_date = %s WHERE id = %s", (yday, yday, ev))
    superuser_sql(
        "UPDATE journal SET effective_date = %s, posting_date = %s WHERE business_event_id = %s", (yday, yday, ev)
    )
    superuser_sql("UPDATE sale SET effective_date = %s WHERE business_event_id = %s", (yday, ev))
    # A replacement that cannot be satisfied aborts the whole amendment: no reversal without replacement.
    r = await owner.post(
        "/api/amendments/drafts", {"target_id": sale["id"], "replacement": {"quantity": "999"}, "reason": "wrong qty"}
    )
    assert r.status_code in (409, 422), r.text
    assert (
        superuser_sql(
            "SELECT count(*) FROM business_event WHERE kind = 'amendment' OR idempotency_key LIKE 'amend-repl:%%'"
        )[0][0]
        == 0
    )
    r = await owner.post(
        "/api/amendments/drafts", {"target_id": sale["id"], "replacement": {"quantity": "8"}, "reason": "wrong qty"}
    )
    assert r.status_code == 201, r.text
    assert r.json()["preview"]["prior_period"] is True
    assert (await owner.confirm(r.json())).status_code == 200
    rows = superuser_sql(
        "SELECT s.effective_date, e.posting_date FROM sale s JOIN business_event e "
        "ON e.id = s.business_event_id WHERE e.idempotency_key LIKE 'amend-repl:%%'"
    )
    assert rows == [(yday, today_kolkata())]
    assert (await owner.get(f"/api/lots/{lot['id']}")).json()["available_quantity"] == "32"


async def test_reversal_blocked_by_dependents_shows_in_preview(owner: ApiClient) -> None:
    farmer = await owner.create_party("Ramesh", ["farmer"], locality="Baldi")
    lot = await owner.create_lot(farmer["id"], quantity="10")
    receipt = superuser_sql("SELECT id FROM confirmation_receipt WHERE kind = 'lot_intake'")[0][0]
    r = await owner.post(f"/api/lots/{lot['id']}/returns/drafts", {"quantity": "4", "reason": "taken back"})
    assert (await owner.confirm(r.json())).status_code == 200
    r = await owner.post(
        "/api/amendments/drafts", {"target_id": str(receipt), "action": "reverse", "reason": "never arrived"}
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "reversal_blocked"


async def test_party_merge_rules(owner: ApiClient, client_factory: Any) -> None:
    a = await owner.create_party("Ramesh", ["farmer"], locality="Baldi")
    b = await owner.create_party("Ramesh Kumar", ["buyer"], locality="Baldi")
    c = await owner.create_party("Suresh", ["farmer"], locality="Rai")
    receipt = await opening(owner, a["id"], "farmer_payable", "300000")
    trusted = await add_staff(owner, client_factory, "+919812340120", "trusted")
    assert (
        await trusted.post("/api/parties/merge-drafts", {"source_party_id": a["id"], "target_party_id": b["id"]})
    ).status_code == 403
    r = await owner.post("/api/parties/merge-drafts", {"source_party_id": a["id"], "target_party_id": a["id"]})
    assert r.status_code == 422
    other = client_factory(owner.app)
    await other.login("+919812349990")
    await other.create_workspace("Other Shop")
    foreign = await other.create_party("Ramesh", ["farmer"], locality="Baldi")
    r = await owner.post("/api/parties/merge-drafts", {"source_party_id": a["id"], "target_party_id": foreign["id"]})
    assert r.status_code == 422

    r = await owner.post("/api/parties/merge-drafts", {"source_party_id": a["id"], "target_party_id": b["id"]})
    assert r.status_code == 201, r.text
    draft = r.json()
    impact = draft["preview"]["impact"]
    assert impact["journal_lines"] == 1 and impact["roles_added_to_target"] == ["farmer"]
    assert draft["preview"]["mapping_version"] == 1
    # A concurrent merge changes the mapping version: stale preview must be refreshed.
    d2 = (
        await owner.post("/api/parties/merge-drafts", {"source_party_id": c["id"], "target_party_id": b["id"]})
    ).json()
    assert (await owner.confirm(d2)).status_code == 200
    r = await owner.confirm(draft)
    assert r.status_code == 409 and r.json()["error"]["code"] == "preview_changed"
    refreshed = r.json()["error"]["details"]["draft"]
    assert refreshed["preview"]["mapping_version"] == 2
    assert (await owner.confirm(refreshed)).status_code == 200

    # History is not rewritten; canonical resolution maps the old id.
    assert superuser_sql("SELECT party_id::text FROM journal_line WHERE party_id IS NOT NULL")[0][0] == a["id"]
    assert (
        superuser_sql(
            "SELECT party_id::text FROM opening_entry WHERE business_event_id = %s", (receipt["business_event_id"],)
        )[0][0]
        == a["id"]
    )
    canon = (await owner.get(f"/api/parties/{a['id']}/canonical")).json()
    assert canon["canonical_party_id"] == b["id"]
    assert set((await owner.get(f"/api/parties/{b['id']}")).json()["roles"]) == {"farmer", "buyer"}
    # Cycles and repeat merges are rejected.
    r = await owner.post("/api/parties/merge-drafts", {"source_party_id": b["id"], "target_party_id": a["id"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "merge_cycle"
    r = await owner.post("/api/parties/merge-drafts", {"source_party_id": a["id"], "target_party_id": c["id"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_merged"
    assert len((await owner.get("/api/party-merges")).json()["items"]) == 2


async def test_merge_blocked_by_pending_draft(owner: ApiClient) -> None:
    a = await owner.create_party("Mohan", ["farmer"], locality="X")
    b = await owner.create_party("Mohan Lal", ["farmer"], locality="X")
    await owner.lot_draft(a["id"])
    draft = (
        await owner.post("/api/parties/merge-drafts", {"source_party_id": a["id"], "target_party_id": b["id"]})
    ).json()
    assert draft["status"] == "blocked" and draft["preview"]["impact"]["open_drafts"] == 1


async def test_amendment_preview_changed_by_competing_sale(owner: ApiClient) -> None:
    farmer = await owner.create_party("Ramesh", ["farmer"], locality="Baldi")
    b1 = await owner.create_party("Gupta", ["buyer"], locality="Azadpur")
    b2 = await owner.create_party("Verma", ["buyer"], locality="Okhla")
    lot = await owner.create_lot(farmer["id"])
    r = await owner.post(
        "/api/sales/drafts",
        {"lot_id": lot["id"], "buyer_id": b1["id"], "quantity": "10", "rate_rupees": "100", "payment_mode": "credit"},
    )
    sale = (await owner.confirm(r.json())).json()["receipt"]
    amend = (
        await owner.post(
            "/api/amendments/drafts",
            {"target_id": sale["id"], "replacement": {"rate_rupees": "90"}, "reason": "rate typo"},
        )
    ).json()
    r = await owner.post(
        "/api/sales/drafts",
        {"lot_id": lot["id"], "buyer_id": b2["id"], "quantity": "5", "rate_rupees": "100", "payment_mode": "credit"},
    )
    assert (await owner.confirm(r.json())).status_code == 200
    r = await owner.confirm(amend)
    assert r.status_code == 409 and r.json()["error"]["code"] == "preview_changed"
    assert superuser_sql("SELECT count(*) FROM business_event WHERE kind = 'amendment'")[0][0] == 0
    assert (await balances(owner, b1["id"]))["buyer_receivable_paise"] == "100000"
    refreshed = r.json()["error"]["details"]["draft"]
    assert refreshed["revision"] == 2
    assert (await owner.confirm(refreshed)).status_code == 200
    assert (await balances(owner, b1["id"]))["buyer_receivable_paise"] == "90000"
    assert (await owner.get(f"/api/lots/{lot['id']}")).json()["available_quantity"] == "25"


async def test_replacement_can_itself_be_corrected(owner: ApiClient) -> None:
    farmer = await owner.create_party("Ramesh", ["farmer"], locality="Baldi")
    b1 = await owner.create_party("Gupta", ["buyer"], locality="Azadpur")
    lot = await owner.create_lot(farmer["id"])
    r = await owner.post(
        "/api/sales/drafts",
        {"lot_id": lot["id"], "buyer_id": b1["id"], "quantity": "10", "rate_rupees": "100", "payment_mode": "credit"},
    )
    sale = (await owner.confirm(r.json())).json()["receipt"]
    d = (
        await owner.post(
            "/api/amendments/drafts",
            {"target_id": sale["id"], "replacement": {"rate_rupees": "90"}, "reason": "rate typo"},
        )
    ).json()
    out = (await owner.confirm(d)).json()["receipt"]["result"]["amendment"]
    repl_event = out["replacement_event_id"]
    d2 = await owner.post(
        "/api/amendments/drafts", {"target_id": repl_event, "replacement": {"quantity": "8"}, "reason": "count was 8"}
    )
    assert d2.status_code == 201, d2.text
    assert d2.json()["preview"]["original"]["fields"]["rate_rupees"] == "90"
    assert (await owner.confirm(d2.json())).status_code == 200
    assert (await balances(owner, b1["id"]))["buyer_receivable_paise"] == "72000"
    assert (await owner.get(f"/api/lots/{lot['id']}")).json()["available_quantity"] == "32"


async def test_merged_party_refused_hidden_and_aggregated(owner: ApiClient) -> None:
    a = await owner.create_party("Ramesh", ["buyer"], locality="Baldi")
    b = await owner.create_party("Ramesh K", ["buyer"], locality="Baldi")
    await opening(owner, a["id"], "buyer_receivable", "1000")
    await opening(owner, b["id"], "buyer_receivable", "500")
    d = (await owner.post("/api/parties/merge-drafts", {"source_party_id": a["id"], "target_party_id": b["id"]})).json()
    assert any("no balance is transferred" in e for e in d["preview"]["effects"])
    assert (await owner.confirm(d)).status_code == 200
    r = await owner.post(
        "/api/opening-balances/drafts",
        {
            "party_id": a["id"],
            "kind": "buyer_receivable",
            "amount_paise": "1",
            "effective_date": "2026-01-01",
            "source_note": "x",
        },
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "party_merged"
    assert r.json()["error"]["details"]["canonical_party_ids"]["party_id"] == b["id"]
    ids = [p["id"] for p in (await owner.get("/api/parties")).json()["items"]]
    assert a["id"] not in ids and b["id"] in ids
    ids = [p["id"] for p in (await owner.get("/api/parties", params={"include_merged": "true"})).json()["items"]]
    assert a["id"] in ids
    bal = (await owner.get(f"/api/parties/{b['id']}/balances")).json()
    assert bal["balances"]["buyer_receivable_paise"] == "500"
    assert bal["aggregated_balances"]["buyer_receivable_paise"] == "1500"
    assert bal["merged_sources"][0]["party_id"] == a["id"]
    assert (await balances(owner, a["id"]))["buyer_receivable_paise"] == "1000"


async def test_non_economic_kind_may_confirm_after_close(owner: ApiClient, app: Any, monkeypatch: Any) -> None:
    """drafts._apply exempts kinds flagged ECONOMIC=False (document delivery) from the closed-day rejection."""
    from uuid import UUID

    from app.documents.delivery import DocumentDelivery
    from app.domain import drafts as drafts_mod
    from app.domain.draft_kinds import HANDLERS, DraftKind, Evaluation, _preview
    from app.identity import Actor

    assert DocumentDelivery.ECONOMIC is False

    class FakeDelivery(DraftKind):
        kind = "document_delivery"
        ECONOMIC = False

        def normalize(self, raw: dict[str, Any]) -> dict[str, Any]:
            return {"note": "x"}

        async def lock(self, conn: Any, ctx: Any, payload: dict[str, Any]) -> None:
            return None

        async def evaluate(self, conn: Any, ctx: Any, payload: dict[str, Any]) -> Evaluation:
            return Evaluation(_preview("deliver"))

        async def commit(self, conn: Any, ctx: Any, payload: dict[str, Any], ev: Any, info: Any) -> tuple:
            return "queued", {}

    monkeypatch.setitem(HANDLERS, "document_delivery", FakeDelivery())
    me = (await owner.get("/api/auth/me", ws=False)).json()
    actor = Actor(
        user_id=UUID(me["user"]["id"]),
        session_id=UUID(int=0),
        is_sample=False,
        phone=None,
        display_name=None,
        preferred_language=None,
    )
    delivery = await drafts_mod.create_draft(app.state.engine, actor, UUID(owner.ws), "document_delivery", {})
    economic = await owner.create_party("Pending", ["farmer"], locality="X")  # posted before close
    assert economic["id"]
    assert (await owner.confirm(await close_draft(owner))).status_code == 200
    r = await owner.confirm(delivery)
    assert r.status_code == 200, r.text
    late = await owner.post("/api/parties/drafts", {"display_name": "Late", "roles": ["farmer"], "locality": "Y"})
    r = await owner.confirm(late.json())
    assert r.status_code == 409 and r.json()["error"]["code"] == "day_closed"
