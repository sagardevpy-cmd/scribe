"""S1-06 party identity: same names and shared phones stay possible, candidates offered, never merged."""

from __future__ import annotations

from typing import Any

from tests.conftest import ApiClient, superuser_sql


async def test_create_farmer_preview_then_confirm(owner: ApiClient) -> None:
    r = await owner.post(
        "/api/parties/drafts",
        {"display_name": "Ramesh", "original_script_name": "रमेश", "roles": ["farmer"], "locality": "Baldi"},
    )
    assert r.status_code == 201
    draft = r.json()
    assert draft["kind"] == "party_create" and draft["status"] == "awaiting_confirmation"
    assert draft["preview"]["candidates"] == [] and draft["preview"]["missing_fields"] == []
    assert draft["preview"]["journal_lines"] == []
    assert superuser_sql("SELECT count(*) FROM party")[0][0] == 0
    party = (await owner.confirm(draft)).json()["receipt"]["result"]["party"]
    assert party["short_ref"] == "F-101"
    assert party["original_script_name"] == "रमेश"
    assert party["roles"] == ["farmer"] and party["phone"] is None


async def test_same_name_requires_distinguishing_detail_and_never_merges(owner: ApiClient) -> None:
    first = await owner.create_party("Ramesh", ["farmer"], locality="Baldi")
    r = await owner.post("/api/parties/drafts", {"display_name": "ramesh ", "roles": ["farmer"]})
    draft = r.json()
    assert draft["status"] == "blocked" and draft["can_confirm"] is False
    assert draft["preview"]["missing_fields"] == ["locality"]
    assert [c["id"] for c in draft["preview"]["candidates"]] == [first["id"]]
    blocked = await owner.confirm(draft)
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "draft_not_confirmable"
    r = await owner.patch(f"/api/drafts/{draft['id']}", {"expected_revision": 1, "patch": {"locality": "Rampur"}})
    assert r.status_code == 200
    patched = r.json()
    assert patched["revision"] == 2 and patched["status"] == "awaiting_confirmation"
    assert patched["preview_hash"] != draft["preview_hash"]
    assert [c["id"] for c in patched["preview"]["candidates"]] == [first["id"]], "candidate still offered"
    second = (await owner.confirm(patched)).json()["receipt"]["result"]["party"]
    assert second["id"] != first["id"] and second["short_ref"] == "F-102"
    rows = superuser_sql("SELECT short_ref, display_name, locality FROM party ORDER BY short_ref")
    assert rows == [("F-101", "Ramesh", "Baldi"), ("F-102", "ramesh", "Rampur")]


async def test_description_also_distinguishes(owner: ApiClient) -> None:
    await owner.create_party("Salim", ["buyer"], description="Shop 4")
    draft = (
        await owner.post("/api/parties/drafts", {"display_name": "Salim", "roles": ["buyer"], "description": "Shop 9"})
    ).json()
    assert draft["status"] == "awaiting_confirmation"
    assert len(draft["preview"]["candidates"]) == 1


async def test_shared_phone_offers_candidate_but_is_allowed(owner: ApiClient) -> None:
    farmer = await owner.create_party("Ramesh", ["farmer"], locality="Baldi", phone="+91 98123 45678")
    draft = (
        await owner.post("/api/parties/drafts", {"display_name": "Suresh", "roles": ["farmer"], "phone": "9812345678"})
    ).json()
    assert [c["id"] for c in draft["preview"]["candidates"]] == [farmer["id"]]
    assert draft["preview"]["missing_fields"] == [] and draft["can_confirm"]
    suresh = (await owner.confirm(draft)).json()["receipt"]["result"]["party"]
    assert suresh["phone"] == "9812345678"
    found = (await owner.get("/api/parties", params={"q": "45678"})).json()["items"]
    assert {p["id"] for p in found} == {farmer["id"], suresh["id"]}


async def test_original_script_alias_case_and_diacritic_search(owner: ApiClient) -> None:
    ramesh = await owner.create_party(
        "Ramésh Kumar", ["farmer"], locality="Baldi", original_script_name="रमेश कुमार", aliases=["Ramu"]
    )
    salim = await owner.create_party("Salim", ["buyer"], description="Shop 4")

    async def ids(**params: Any) -> list[str]:
        return [p["id"] for p in (await owner.get("/api/parties", params=params)).json()["items"]]

    assert await ids(q="RAMESH") == [ramesh["id"]]
    assert await ids(q="रमेश") == [ramesh["id"]]
    assert await ids(q="ramu") == [ramesh["id"]]
    assert await ids(q="baldi") == [ramesh["id"]]
    assert await ids(q="F-101") == [ramesh["id"]]
    assert await ids(role="buyer") == [salim["id"]]
    assert set(await ids()) == {ramesh["id"], salim["id"]}
    assert await ids(q="%") == []
    party = (await owner.get(f"/api/parties/{ramesh['id']}")).json()
    assert party["display_name"] == "Ramésh Kumar" and party["original_script_name"] == "रमेश कुमार"


async def test_short_refs_by_role_and_dual_role(owner: ApiClient) -> None:
    b1 = await owner.create_party("Salim", ["buyer"], description="Shop 4")
    b2 = await owner.create_party("Anwar", ["buyer"], description="Shop 5")
    dual = await owner.create_party("Mohan", ["buyer", "farmer"], locality="Kheda")
    f1 = await owner.create_party("Gopal", ["farmer"], locality="Rampur")
    assert [b1["short_ref"], b2["short_ref"], dual["short_ref"], f1["short_ref"]] == [
        "B-001",
        "B-002",
        "B-003",
        "F-101",
    ]
    assert dual["roles"] == ["farmer", "buyer"]


async def test_party_validation(owner: ApiClient) -> None:
    r = await owner.post("/api/parties/drafts", {"display_name": "", "roles": ["seller"], "phone": "abc"})
    fields = r.json()["error"]["details"]["fields"]
    assert r.status_code == 422 and {"display_name", "roles", "phone"} <= set(fields)
    r = await owner.post("/api/parties/drafts", {"display_name": "X", "roles": ["farmer"], "workspace_id": "x"})
    assert r.status_code == 422 and "workspace_id" in r.json()["error"]["details"]["fields"]


async def test_cancel_party_draft_creates_nothing(owner: ApiClient) -> None:
    draft = (await owner.post("/api/parties/drafts", {"display_name": "Temp", "roles": ["farmer"]})).json()
    r = await owner.post(f"/api/drafts/{draft['id']}/cancel")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert (await owner.confirm(draft)).json()["error"]["code"] == "draft_not_confirmable"
    assert superuser_sql("SELECT count(*) FROM party")[0][0] == 0
