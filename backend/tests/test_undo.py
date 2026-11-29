"""D41 Undo of a recorded entry: reversing amendment confirmed at once; original kept and shown reversed."""

from __future__ import annotations

import uuid
from typing import Any

from tests.conftest import ApiClient, superuser_sql
from tests.money_helpers import balances, confirm_ok, draft_ok, sale
from tests.test_s4_dayclose import add_staff


async def _undo(c: ApiClient, draft_id: str, key: str | None = None, ws: str | None = None, **kw: Any) -> Any:
    headers = {"Idempotency-Key": key} if key else {}
    return await c.post(f"/api/workspaces/{ws or c.ws}/receipts/{draft_id}/undo", kw or None, ws=False, headers=headers)


async def _feed(c: ApiClient, **params: Any) -> list[dict[str, Any]]:
    r = await c.get(f"/api/workspaces/{c.ws}/activity", ws=False, params=params)
    assert r.status_code == 200, r.text
    return r.json()["items"]


async def test_undo_sale_then_replay_and_second_undo(owner: ApiClient, farmer: dict[str, Any]) -> None:
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    lot = await owner.create_lot(farmer["id"])
    s = await sale(owner, lot["id"], buyer["id"], "12", "340", "credit")
    assert (await balances(owner, buyer["id"]))["buyer_receivable_paise"] == "408000"

    r = await _undo(owner, s["draft"]["id"], "undo-key-0001")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["replayed"] is False and out["receipt"]["kind"] == "amendment"
    assert out["receipt"]["short_ref"].startswith("R-") and out["draft"]["status"] == "committed"
    assert out["undone"] == {
        "draft_id": s["draft"]["id"],
        "receipt_id": s["receipt"]["id"],
        "receipt_ref": s["receipt"]["short_ref"],
        "kind": "sale",
        "business_event_id": s["receipt"]["business_event_id"],
    }
    assert (await balances(owner, buyer["id"]))["buyer_receivable_paise"] == "0"
    assert (await owner.get(f"/api/lots/{lot['id']}")).json()["available_quantity"] == "40"
    # The original sale is still on record, shown reversed, with the undo listed as a correction.
    assert superuser_sql("SELECT count(*) FROM sale")[0][0] == 1
    items = await _feed(owner)
    sale_item = next(i for i in items if i["kind"] == "sale")
    assert sale_item["reversed"] is True and sale_item["draft_id"] == s["draft"]["id"]
    amend = next(i for i in items if i["kind"] == "correction")
    assert amend["detail"]["original_event_id"] == s["receipt"]["business_event_id"]
    assert amend["detail"]["action"] == "reverse" and amend["short_ref"] == out["receipt"]["short_ref"]

    # Retrying with the same key returns the same reversal receipt and posts nothing new.
    before = superuser_sql("SELECT count(*) FROM business_event")[0][0]
    again = await _undo(owner, s["draft"]["id"], "undo-key-0001")
    assert again.status_code == 200, again.text
    assert again.json()["replayed"] is True and again.json()["receipt"]["id"] == out["receipt"]["id"]
    assert superuser_sql("SELECT count(*) FROM business_event")[0][0] == before
    assert superuser_sql("SELECT count(*) FROM amendment_link")[0][0] == 1

    # A fresh undo of an already reversed entry is refused with the existing envelope.
    r = await _undo(owner, s["draft"]["id"], "undo-key-0002")
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_amended"
    # The undo itself cannot be undone through this endpoint.
    r = await _undo(owner, out["draft"]["id"], "undo-key-0003")
    assert r.status_code == 422 and r.json()["error"]["code"] == "validation_failed", r.text
    assert superuser_sql("SELECT count(*) FROM amendment_link")[0][0] == 1


async def test_undo_collection(owner: ApiClient, farmer: dict[str, Any]) -> None:
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    lot = await owner.create_lot(farmer["id"])
    await sale(owner, lot["id"], buyer["id"], "10", "300", "credit")
    c = await confirm_ok(
        owner,
        await draft_ok(
            owner, "/api/collections/drafts", {"party_id": buyer["id"], "amount_paise": "100000", "mode": "cash"}
        ),
    )
    assert (await balances(owner, buyer["id"]))["buyer_receivable_paise"] == "200000"
    r = await _undo(owner, c["draft"]["id"], f"undo-{uuid.uuid4()}", reason="Entered twice")
    assert r.status_code == 200, r.text
    assert r.json()["undone"]["kind"] == "collection"
    assert (await balances(owner, buyer["id"]))["buyer_receivable_paise"] == "300000"
    coll = next(i for i in await _feed(owner, kind="money") if i["subtype"] == "collection")
    assert coll["reversed"] is True
    reason = superuser_sql("SELECT reason FROM amendment_link")[0][0]
    assert reason == "Entered twice"
    summary = (await owner.get("/api/reports/day-summary")).json()
    assert summary["collections_by_mode"]["cash"] == "0"


async def test_undo_lot_intake_without_sales(owner: ApiClient, farmer: dict[str, Any]) -> None:
    lot = await owner.create_lot(farmer["id"], quantity="25")
    draft_id = superuser_sql(
        "SELECT draft_id::text FROM confirmation_receipt WHERE kind = 'lot_intake' AND result->'lot'->>'id' = %s",
        (lot["id"],),
    )[0][0]
    r = await _undo(owner, draft_id, f"undo-{uuid.uuid4()}")
    assert r.status_code == 200, r.text
    assert r.json()["undone"]["kind"] == "lot_intake"
    assert (await owner.get(f"/api/lots/{lot['id']}")).json()["available_quantity"] == "0"
    arrival = next(i for i in await _feed(owner, kind="arrival"))
    assert arrival["reversed"] is True and arrival["lot"]["id"] == lot["id"]


async def test_undo_refused_when_dependents_exist(owner: ApiClient, farmer: dict[str, Any]) -> None:
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    lot = await owner.create_lot(farmer["id"])
    s = await sale(owner, lot["id"], buyer["id"], "10", "300", "credit")
    await confirm_ok(
        owner,
        await draft_ok(
            owner, "/api/collections/drafts", {"party_id": buyer["id"], "amount_paise": "100000", "mode": "cash"}
        ),
    )
    before = superuser_sql("SELECT count(*) FROM business_event")[0][0]
    r = await _undo(owner, s["draft"]["id"], f"undo-{uuid.uuid4()}")
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "reversal_blocked" and r.json()["error"]["details"]["problems"]
    assert superuser_sql("SELECT count(*) FROM business_event")[0][0] == before
    assert superuser_sql("SELECT count(*) FROM amendment_link")[0][0] == 0
    assert not any(i["reversed"] for i in await _feed(owner))


async def test_undo_validation_permissions_and_isolation(
    owner: ApiClient, farmer: dict[str, Any], client_factory: Any
) -> None:
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    lot = await owner.create_lot(farmer["id"])
    s = await sale(owner, lot["id"], buyer["id"], "5", "300", "credit")
    did = s["draft"]["id"]

    assert (await _undo(owner, did)).status_code == 422  # no Idempotency-Key
    assert (await _undo(owner, did, "short")).status_code == 422
    assert (await _undo(owner, did, f"undo-{uuid.uuid4()}", reason="")).status_code == 422
    assert (await _undo(owner, str(uuid.uuid4()), f"undo-{uuid.uuid4()}")).status_code == 404
    assert (await _undo(owner, "not-a-uuid", f"undo-{uuid.uuid4()}")).status_code == 404

    # Same capability as a manual correction: payments staff may not undo; trusted staff may.
    payments = await add_staff(owner, client_factory, "+919812340177", "payments")
    assert (await _undo(payments, did, f"undo-{uuid.uuid4()}")).status_code == 403

    # Another business cannot undo A's entry, whether it names its own workspace or A's.
    other = client_factory(owner.app)
    await other.login("+919812349997")
    await other.create_workspace("Verma Fruits")
    assert (await _undo(other, did, f"undo-{uuid.uuid4()}")).status_code == 404
    assert (await _undo(other, did, f"undo-{uuid.uuid4()}", ws=owner.ws)).status_code in (403, 404)
    assert superuser_sql("SELECT count(*) FROM amendment_link")[0][0] == 0

    trusted = await add_staff(owner, client_factory, "+919812340178", "trusted")
    r = await _undo(trusted, did, f"undo-{uuid.uuid4()}")
    assert r.status_code == 200, r.text


async def test_undo_after_day_close_is_refused_without_leaving_a_draft(
    owner: ApiClient, farmer: dict[str, Any]
) -> None:
    lot = await owner.create_lot(farmer["id"], quantity="10")
    carry = (await owner.post(f"/api/lots/{lot['id']}/carry/drafts", {})).json()
    c = await confirm_ok(owner, carry)
    close = (await owner.post("/api/day-close/drafts", {})).json()
    await confirm_ok(owner, close)
    r = await _undo(owner, c["draft"]["id"], f"undo-{uuid.uuid4()}")
    assert r.status_code == 422 and "lot_carry" in r.text, r.text
    open_drafts = superuser_sql("SELECT count(*) FROM draft WHERE status IN ('awaiting_confirmation', 'blocked')")
    assert open_drafts[0][0] == 0
    lot_receipt = superuser_sql("SELECT draft_id::text FROM confirmation_receipt WHERE kind = 'lot_intake'")[0][0]
    r = await _undo(owner, lot_receipt, f"undo-{uuid.uuid4()}")
    assert r.status_code == 409 and r.json()["error"]["code"] == "day_closed", r.text
    open_drafts = superuser_sql("SELECT count(*) FROM draft WHERE status IN ('awaiting_confirmation', 'blocked')")
    assert open_drafts[0][0] == 0
