"""Canonical statements: golden lot patti numbers, re-render without posting, revisions, scoping, native scripts.

PDF assertions parse the real WeasyPrint output with pypdf (text extraction + embedded font names)."""

from __future__ import annotations

import io
import re
import unicodedata
from typing import Any

import pytest
from pypdf import PdfReader

from tests.conftest import ApiClient, superuser_sql
from tests.money_helpers import confirm_ok, draft_ok, opening, sale

ECONOMIC_TABLES = (
    "business_event",
    "journal",
    "journal_line",
    "payment",
    "allocation",
    "advance_recovery",
    "settlement",
    "quantity_movement",
)


def economic_counts() -> dict[str, int]:
    return {t: superuser_sql(f"SELECT count(*) FROM {t}")[0][0] for t in ECONOMIC_TABLES}


def pdf_text(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    return unicodedata.normalize("NFC", "\n".join(page.extract_text() or "" for page in reader.pages))


def pdf_fonts(data: bytes) -> set[str]:
    reader = PdfReader(io.BytesIO(data))
    names: set[str] = set()
    for page in reader.pages:
        fonts = page["/Resources"].get_object().get("/Font", {})
        for ref in fonts.get_object().values():
            font = ref.get_object()
            names.add(str(font.get("/BaseFont", "")))
            for desc in font.get("/DescendantFonts", []) or []:
                d = desc.get_object()
                fd = d.get("/FontDescriptor")
                if fd is not None and any(k in fd.get_object() for k in ("/FontFile", "/FontFile2", "/FontFile3")):
                    names.add("embedded:" + str(d.get("/BaseFont", "")))
            fd = font.get("/FontDescriptor")
            if fd is not None and any(k in fd.get_object() for k in ("/FontFile", "/FontFile2", "/FontFile3")):
                names.add("embedded:" + str(font.get("/BaseFont", "")))
    return names


async def golden_lot(owner: ApiClient, *, settle: bool = True) -> dict[str, Any]:
    ramesh = await owner.create_party("Ramesh", ["farmer"], locality="Baldi", original_script_name="रमेश")
    salim = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    pappu = await owner.create_party("Pappu", ["buyer"], locality="Azadpur")
    gupta = await owner.create_party("Gupta", ["buyer"], locality="Azadpur")
    await opening(owner, ramesh["id"], "farmer_advance", "200000")
    await opening(owner, salim["id"], "buyer_receivable", "650000")
    lot = await owner.create_lot(ramesh["id"], advance_context={"kind": "existing"}, transport_paise="0")
    await sale(owner, lot["id"], salim["id"], "12", "340", "credit")
    await sale(owner, lot["id"], pappu["id"], "18", "330", "cash")
    await sale(owner, lot["id"], gupta["id"], "10", "320", "credit")
    out = {"farmer": ramesh, "salim": salim, "pappu": pappu, "gupta": gupta, "lot": lot}
    if settle:
        await settle_lot(owner, lot["id"])
    return out


async def settle_lot(owner: ApiClient, lot_id: str) -> dict[str, Any]:
    adv = superuser_sql("SELECT id::text FROM advance WHERE source = 'opening'")[0][0]
    d = await draft_ok(owner, "/api/settlements/drafts", {"subject": "lot", "lot_id": lot_id, "advance_ids": [adv]})
    assert d["can_confirm"], d
    return await confirm_ok(owner, d)


async def issue(owner: ApiClient, body: dict[str, Any], status: int = 201) -> dict[str, Any]:
    r = await owner.post("/api/statements", body)
    assert r.status_code == status, r.text
    return r.json()


async def download(owner: ApiClient, doc: dict[str, Any], language: str | None = None) -> bytes:
    url = doc["download_url"] if language is None else f"/api/documents/{doc['id']}/pdf?language={language}"
    r = await owner.get(url)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert "no-store" in r.headers["cache-control"]
    assert r.content.startswith(b"%PDF-")
    return r.content


async def test_golden_lot_patti_numbers_and_reprint_posts_nothing(owner: ApiClient) -> None:
    g = await golden_lot(owner)
    before = economic_counts()
    advance_before = superuser_sql("SELECT count(*), coalesce(sum(amount_paise), 0) FROM advance_recovery")

    doc = await issue(owner, {"type": "lot_patti", "subject_id": g["lot"]["id"], "language": "en"})
    assert doc["serial"] == "P-0001" and doc["revision"] == 1 and doc["type"] == "lot_patti"
    assert doc["subject"]["ref"] == g["lot"]["short_ref"] and doc["status"] in ("open", "closed")
    assert doc["settlement_status"] == "finalised"
    t = doc["totals"]
    assert (t["gross_paise"], t["farmer_commission_paise"], t["labour_paise"], t["transport_paise"]) == (
        "1322000",
        "79300",
        "20000",
        "0",
    )
    assert (t["advance_recovered_paise"], t["net_payable_paise"]) == ("200000", "1022700")
    assert doc["download_url"] == f"/api/documents/{doc['id']}/pdf?language=en"

    pdf = await download(owner, doc)
    text = pdf_text(pdf)
    for expected in (
        "₹13,220.00",
        "₹793.00",
        "₹200.00",
        "₹2,000.00",
        "₹10,227.00",
        "₹4,080.00",
        "₹5,940.00",
        "₹3,200.00",
        "₹340.00",
        "Salim",
        "Pappu",
        "Gupta",
        "Ramesh",
        "F-101",
        "Baldi",
        "Tomato",
        "Lot patti",
        "Gross sales",
        "Farmer commission",
        "Labour (hamali)",
        "Advance recovered",
        "Net payable",
        "Remaining payable",
        "P-0001",
    ):
        assert expected in text, (expected, text)
    for qty in ("40", "12", "18", "10"):
        assert qty in text

    # Re-issue the same posted snapshot: same document, no new revision, no economic rows.
    again = await issue(owner, {"type": "lot_patti", "subject_id": g["lot"]["id"], "language": "en"}, status=200)
    assert again["id"] == doc["id"] and again["revision"] == 1 and again["source_hash"] == doc["source_hash"]
    assert await download(owner, again) == pdf
    # Another language renders from the same snapshot: still revision 1, still no posting.
    hi = await issue(owner, {"type": "lot_patti", "subject_id": g["lot"]["id"], "language": "hi"}, status=200)
    assert hi["id"] == doc["id"] and hi["revision"] == 1 and sorted(hi["languages_rendered"]) == ["en", "hi"]
    assert "₹10,227.00" in pdf_text(await download(owner, hi))
    assert economic_counts() == before
    assert superuser_sql("SELECT count(*), coalesce(sum(amount_paise), 0) FROM advance_recovery") == advance_before
    assert superuser_sql("SELECT count(*) FROM document") == [(1,)]
    assert superuser_sql("SELECT count(*) FROM document_rendering") == [(2,)]
    sha = superuser_sql(
        "SELECT a.sha256, a.size_bytes FROM artifact a JOIN document_rendering r ON r.artifact_id = a.id "
        "WHERE r.language = 'en'"
    )
    import hashlib

    assert sha == [(hashlib.sha256(pdf).hexdigest(), len(pdf))]
    audit = superuser_sql("SELECT action FROM audit_event WHERE target_type = 'document' ORDER BY created_at")
    assert ("document.issued",) in audit and ("document.downloaded",) in audit


async def test_revision_increments_only_when_posted_snapshot_changes(owner: ApiClient) -> None:
    g = await golden_lot(owner, settle=False)
    body = {"type": "lot_patti", "subject_id": g["lot"]["id"], "language": "en"}
    r1 = await issue(owner, body)
    assert r1["revision"] == 1 and r1["settlement_status"] == "provisional"
    assert r1["totals"]["advance_recovered_paise"] == "0"
    pdf1 = await download(owner, r1)
    assert "Not finalised yet" in pdf_text(pdf1)
    assert (await issue(owner, body, status=200))["id"] == r1["id"]

    await settle_lot(owner, g["lot"]["id"])
    r2 = await issue(owner, body)
    assert r2["revision"] == 2 and r2["serial"] == r1["serial"] and r2["predecessor_id"] == r1["id"]
    assert r2["source_hash"] != r1["source_hash"]
    assert r2["totals"]["net_payable_paise"] == "1022700"
    # Old revision is preserved byte for byte with its own snapshot.
    old = (await owner.get(f"/api/documents/{r1['id']}")).json()
    assert old["revision"] == 1 and old["snapshot"]["settlement_status"] == "provisional"
    assert [x["revision"] for x in old["revisions"]] == [1, 2]
    assert await download(owner, r1) == pdf1
    listed = (await owner.get("/api/documents", params={"subject_id": g["lot"]["id"]})).json()["items"]
    assert [d["revision"] for d in listed][:2] == [2, 1]
    # A payout after settlement changes the posted picture: new revision, attributed as paid earlier.
    payout = await draft_ok(
        owner, "/api/payouts/drafts", {"farmer_id": g["farmer"]["id"], "amount_paise": "500000", "mode": "cash"}
    )
    await confirm_ok(owner, payout)
    r3 = await issue(owner, body)
    assert r3["revision"] == 3 and r3["predecessor_id"] == r2["id"]
    assert r3["totals"]["prior_payouts_paise"] == "500000"
    assert r3["totals"]["remaining_payable_paise"] == "522700"
    assert r3["totals"]["farmer_account_payable_paise"] == "522700"
    assert "₹5,227.00" in pdf_text(await download(owner, r3))
    # Immutable at the database level, even for the owner role.
    with pytest.raises(Exception, match="immutable"):
        superuser_sql("UPDATE document SET revision = 9 WHERE id = %s", (r1["id"],))


async def test_cross_workspace_documents_are_not_found(owner: ApiClient, client_factory: Any) -> None:
    g = await golden_lot(owner)
    doc = await issue(owner, {"type": "lot_patti", "subject_id": g["lot"]["id"], "language": "en"})
    other = client_factory()
    await other.login("+919800000002")
    await other.create_workspace("Other Traders")
    for url in (f"/api/documents/{doc['id']}", f"/api/documents/{doc['id']}/pdf", doc["download_url"]):
        r = await other.get(url)
        assert r.status_code == 404, (url, r.text)
        assert r.json()["error"]["code"] == "not_found"
    assert (await other.get("/api/documents")).json()["items"] == []
    r = await other.post("/api/statements", {"type": "lot_patti", "subject_id": g["lot"]["id"]})
    assert r.status_code == 404
    # Selecting the other business with this session is refused too.
    r = await other.get(f"/api/documents/{doc['id']}", ws=owner.ws)
    assert r.status_code == 404
    # No session: not authenticated, never a public link.
    anon = client_factory()
    r = await anon.get(doc["download_url"], ws=owner.ws)
    assert r.status_code == 401


async def test_daily_patti_and_buyer_statement(owner: ApiClient) -> None:
    g = await golden_lot(owner, settle=False)
    before = economic_counts()
    daily = await issue(owner, {"type": "farmer_daily_patti", "subject_id": g["farmer"]["id"], "language": "en"})
    assert daily["serial"] == "D-0001" and daily["status"] == "open_lots"
    assert daily["totals"]["gross_paise"] == "1322000"
    text = pdf_text(await download(owner, daily))
    assert "Daily statement (open lots)" in text and "₹13,220.00" in text
    assert "Open / carried" in text

    stmt = await issue(owner, {"type": "buyer_statement", "subject_id": g["salim"]["id"], "language": "en"})
    assert stmt["serial"] == "S-0001"
    snap = (await owner.get(f"/api/documents/{stmt['id']}")).json()["snapshot"]
    assert snap["opening"]["buyer_receivable_paise"] == "650000"
    assert snap["closing"]["buyer_receivable_paise"] == "1058000"
    text = pdf_text(await download(owner, stmt))
    assert "₹6,500.00" in text and "₹4,080.00" in text and "₹10,580.00" in text
    assert economic_counts() == before

    r = await owner.post("/api/statements", {"type": "buyer_statement", "subject_id": g["farmer"]["id"]})
    assert r.status_code == 404
    r = await owner.post("/api/statements", {"type": "lot_patti", "subject_id": g["lot"]["id"], "language": "xx"})
    assert r.status_code == 422
    r = await owner.post("/api/statements", {"type": "invoice", "subject_id": g["lot"]["id"]})
    assert r.status_code == 422


SCRIPTS = {
    "hi": ("लॉट पट्टी", "Devanagari"),
    "mr": ("लॉट पट्टी", "Devanagari"),
    "te": ("లాట్ పట్టీ", "Telugu"),
    "ta": ("லாட் பட்டி", "Tamil"),
    "pa": ("ਲਾਟ ਪੱਟੀ", "Gurmukhi"),
    "bn": ("লট পট্টি", "Bengali"),
}


def script_font_clusters(data: bytes, script: str) -> tuple[bool, list[str]]:
    """(embedded, multi-codepoint glyph mappings) for the font covering the script. A glyph whose ToUnicode
    entry spans several code points (conjuncts, vowel-sign clusters) only exists after OpenType shaping."""
    reader = PdfReader(io.BytesIO(data))
    clusters: list[str] = []
    embedded = False
    for page in reader.pages:
        for ref in page["/Resources"].get_object()["/Font"].get_object().values():
            font = ref.get_object()
            if script.lower() not in str(font.get("/BaseFont", "")).lower():
                continue
            desc = font["/DescendantFonts"][0].get_object() if "/DescendantFonts" in font else font
            fd = desc["/FontDescriptor"].get_object()
            embedded = embedded or any(k in fd for k in ("/FontFile", "/FontFile2", "/FontFile3"))
            cmap = font["/ToUnicode"].get_object().get_data().decode("latin-1")
            for dest in re.findall(r"<[0-9A-Fa-f]+>\s*<([0-9A-Fa-f]+)>", cmap):
                text = bytes.fromhex(dest).decode("utf-16-be")
                if len(text) > 1:
                    clusters.append(text)
    return embedded, clusters


@pytest.mark.parametrize("language", sorted(SCRIPTS))
async def test_native_script_pdf_text_and_fonts(owner: ApiClient, language: str) -> None:
    g = await golden_lot(owner)
    doc = await issue(owner, {"type": "lot_patti", "subject_id": g["lot"]["id"], "language": language})
    assert doc["language"] == language
    pdf = await download(owner, doc)
    text = pdf_text(pdf)
    title, script = SCRIPTS[language]
    assert unicodedata.normalize("NFC", title) in text, (language, text[:400])
    for amount in ("₹13,220.00", "₹793.00", "₹200.00", "₹2,000.00", "₹10,227.00", "F-101", "Ramesh"):
        assert amount in text, (language, amount)
    embedded, clusters = script_font_clusters(pdf, script)
    assert embedded, (language, pdf_fonts(pdf))
    assert clusters, f"{language}: no shaped cluster glyphs found"
    assert "\ufffd" not in text


async def test_buyer_paid_labour_on_buyer_statement_not_farmer_patti(client_factory: Any) -> None:
    owner = client_factory()
    await owner.login("+919800000004")
    charges = {
        "commission": {"payer": "farmer", "farmer_percent": "6", "buyer_percent": "0"},
        "labour": {"basis": "per_unit", "payer": "buyer", "rate_rupees": "5.00", "unit": "crate"},
        "transport": {"basis": "none", "payer": "farmer"},
    }
    await owner.create_workspace("Buyer Labour Traders", charges=charges)
    farmer = await owner.create_party("Mohan", ["farmer"], locality="Narela")
    buyer = await owner.create_party("Salim", ["buyer"], locality="Azadpur")
    lot = await owner.create_lot(farmer["id"], quantity="10")
    await sale(owner, lot["id"], buyer["id"], "10", "100", "credit")

    stmt = await issue(owner, {"type": "buyer_statement", "subject_id": buyer["id"], "language": "en"})
    assert stmt["totals"]["buyer_labour_paise"] == "5000"
    assert stmt["totals"]["gross_paise"] == "100000"
    snap = (await owner.get(f"/api/documents/{stmt['id']}")).json()["snapshot"]
    assert snap["closing"]["buyer_receivable_paise"] == "105000"
    text = pdf_text(await download(owner, stmt))
    assert "₹50.00" in text and "₹1,050.00" in text

    patti = await issue(owner, {"type": "lot_patti", "subject_id": lot["id"], "language": "en"})
    assert patti["totals"]["labour_paise"] == "0"
    assert patti["totals"]["net_payable_paise"] == str(100000 - 6000)
