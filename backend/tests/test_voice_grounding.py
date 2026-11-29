"""Reply grounding check (D42). Pure unit tests over synthetic tool results; no DB, no model."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.voice.grounding import GroundingResult, check_reply, explain

LOT_TOOL = [
    {
        "tool": "settlement_preview",
        "result": {
            "farmer": "रमेश",
            "quantity": "40",
            "unit": "crate",
            "rate_rupees": "400",
            "gross_paise": "1600000",
            "commission_paise": "96000",
            "labour_paise": "20000",
            "net_payable_paise": "1484000",
            "patti_ref": "P-0001",
        },
    }
]
HINDI_REPLY = "रमेश का लॉट: 40 क्रेट × ₹400 = ₹16,000; कमीशन ₹960; हमाली ₹200; ₹14,840 रमेश को देना है। पट्टी P-0001 तैयार।"


def check(reply: str, *, tools=None, snapshot=None, user_text: str = "", committed=None) -> GroundingResult:
    return check_reply(
        reply,
        tool_results=LOT_TOOL if tools is None else tools,
        snapshot=snapshot,
        user_text=user_text,
        committed_refs=committed or set(),
    )


def test_grounded_hindi_reply_passes() -> None:
    result = check(HINDI_REPLY)
    assert result == GroundingResult(ok=True, problems=[])


def test_ungrounded_amount_fails() -> None:
    result = check(HINDI_REPLY.replace("₹14,840", "₹14,800"))
    assert not result.ok
    assert result.problems == ["ungrounded_amount:14800"]


def test_paisa_exact_and_whole_rupee_only_for_zero_paise() -> None:
    tools = [{"balance_paise": 1484050, "other_paise": 1484000}]
    assert check("बकाया ₹14,840.50", tools=tools).ok
    assert check("बकाया ₹14,840", tools=tools).ok
    assert check("बकाया ₹14,840.00", tools=tools).ok
    only_fifty = [{"balance_paise": 1484050}]
    assert check("बकाया ₹14,840", tools=only_fifty).problems == ["ungrounded_amount:14840"]
    assert check("बकाया ₹14,841", tools=only_fifty).problems == ["ungrounded_amount:14841"]


@pytest.mark.parametrize(
    "reply",
    [
        "रमेश का बैलेंस -₹14,840 है",
        "Balance: −₹14,840",
        "balance = - ₹14,840",
        "बकाया ₹-14,840",
        "बकाया Rs -14840",
        "बकाया -14840 रुपये",
    ],
)
def test_minus_sign_fails(reply: str) -> None:
    result = check(reply)
    assert not result.ok
    assert "negative_amount:14840" in result.problems


def test_binary_minus_dash_separator_and_ref_hyphen_are_not_negative() -> None:
    assert check("₹16,000 − ₹960 − ₹200 = ₹14,840").ok
    assert check("रमेश – ₹14,840 देना है").ok
    assert check("पट्टी P-0001: ₹14,840").ok


def test_devanagari_digits() -> None:
    assert check("रमेश का लॉट: ४० क्रेट × ₹४०० = ₹१६,०००; ₹१४,८४० रमेश को देना है।").ok
    assert check("₹१४,८०० रमेश को देना है।").problems == ["ungrounded_amount:14800"]
    devanagari_tools = [{"net": "₹१४,८४० देना है"}]
    assert check("₹14,840 देना है", tools=devanagari_tools).ok


def test_indian_and_western_grouping_and_large_amounts() -> None:
    tools = [{"amount_paise": 12500050}]
    assert check("कुल ₹1,25,000.50", tools=tools).ok
    assert check("Total ₹125,000.50", tools=tools).ok
    assert check("कुल 1,25,000.50 रुपये", tools=tools).ok
    assert check("कुल ₹1,25,000", tools=tools).problems == ["ungrounded_amount:125000"]


def test_lakh_multiplier() -> None:
    tools = [{"amount_paise": 15000000}]
    assert check("कुल ₹1.5 लाख", tools=tools).ok
    assert check("kul 2 lakh rupaye", tools=tools).problems == ["ungrounded_amount:200000"]


@pytest.mark.parametrize(
    "reply",
    [
        "Ramesh's lot: 40 crates at ₹400 = ₹16,000; commission ₹960; labour ₹200; pay Ramesh ₹14,840. "
        "Patti P-0001 ready.",
        "Ramesh ka lot: 40 crate × Rs 400 = Rs. 16,000; commission 960 rupaye; hamali ₹200; "
        "Ramesh ko 14840 rupees dene hain.",
        "Ramesh ko 14,840/- dena hai, 40 crate ke liye",
    ],
)
def test_english_and_hinglish_grounded(reply: str) -> None:
    result = check(reply)
    assert result.ok, result.problems


def test_english_and_hinglish_ungrounded() -> None:
    assert check("Pay Ramesh Rs 14,800.").problems == ["ungrounded_amount:14800"]
    assert check("Ramesh ko 14800 rupaye dene hain").problems == ["ungrounded_amount:14800"]


def test_quantities_grounded_exactly() -> None:
    assert check("40 क्रेट").ok
    assert check("42 क्रेट").problems == ["ungrounded_quantity:42"]
    assert check("20 kg").problems == ["ungrounded_quantity:20"]
    tools = [{"quantity": "2.500", "unit": "quintal"}]
    assert check("2.5 quintal", tools=tools).ok
    assert check("250 kg", tools=tools).problems == ["ungrounded_quantity:250"]


def test_user_words_ground_values_but_not_as_paise() -> None:
    assert check("₹500 जमा करूँ?", tools=[], user_text="रमेश से 500 रुपये मिले").ok
    assert check("₹5 जमा करूँ?", tools=[], user_text="रमेश से 500 रुपये मिले").problems == ["ungrounded_amount:5"]


def test_snapshot_grounds_balances() -> None:
    snapshot = {"parties": [{"name": "सुरेश", "balance_paise": 250000, "direction": "receivable"}]}
    assert check("सुरेश से ₹2,500 लेना है", tools=[], snapshot=snapshot).ok
    assert check("सुरेश से ₹2,600 लेना है", tools=[], snapshot=snapshot).problems == ["ungrounded_amount:2600"]


def test_claim_of_recording_without_commit_fails() -> None:
    for reply in (
        "रमेश की एंट्री दर्ज हो गई, ₹14,840 देना है।",
        "Entry ho gayi: ₹14,840",
        "Saved. Ramesh gets ₹14,840.",
        "I have recorded the sale for ₹16,000.",
        "रसीद बन गई और भुगतान हो गया।",
        "रिकॉर्ड कर दिया।",
        "save ho gaya",
    ):
        result = check(reply)
        assert "claims_record_without_commit" in result.problems, reply


def test_claim_with_commit_passes() -> None:
    result = check("रमेश की एंट्री दर्ज हो गई (R-0006), ₹14,840 देना है।", committed={"R-0006"})
    assert result.ok, result.problems


def test_unknown_receipt_ref_fails() -> None:
    result = check("Entry ho gayi, receipt R-0007.", committed={"R-0006"})
    assert result.problems == ["unknown_ref:R-0007"]
    assert check("आपकी रसीद R-0099 है").problems == ["unknown_ref:R-0099"]
    assert check("lot L-0009 khula hai").problems == ["unknown_ref:L-0009"]


def test_known_but_uncommitted_receipt_cannot_be_claimed_as_recorded() -> None:
    tools = [{"recent": [{"ref": "R-0003", "amount_paise": 50000}]}]
    assert check("पिछली रसीद R-0003 ₹500 की है", tools=tools).ok
    result = check("R-0003 दर्ज हो गई", tools=tools, committed={"R-0006"})
    assert result.problems == ["claims_record_of_uncommitted:R-0003"]


def test_non_claims_are_not_flagged() -> None:
    for reply in (
        "पट्टी P-0001 तैयार।",
        "क्या मैं ₹14,840 की एंट्री दर्ज करूँ?",
        "Should I record ₹14,840 for Ramesh?",
        "Entry record nahi hui, rate batayein.",
        "This will be recorded once you confirm.",
        "एंट्री दर्ज नहीं हुई।",
    ):
        result = check(reply)
        assert result.ok, (reply, result.problems)


def test_refs_dates_and_times_are_ignored() -> None:
    reply = (
        "30/11/2026 को 10:30 बजे रसीद R-0006 बनी; 2026-11-30 का लॉट L-0001, फ़ाइल F-102, पट्टी P-0001। "
        "30 नवंबर 2026, Nov 30, 4 pm."
    )
    tools = [{"refs": ["R-0006", "L-0001", "F-102", "P-0001"]}]
    assert check(reply, tools=tools).ok


def test_ref_digits_do_not_ground_amounts() -> None:
    tools = [{"ref": "R-0006", "lot": "L-0400", "id": "6f1c2e7a-1b2c-4d5e-8f90-123456789abc", "on": "2026-11-30"}]
    assert check("₹400", tools=tools).problems == ["ungrounded_amount:400"]
    assert check("₹6", tools=tools).problems == ["ungrounded_amount:6"]
    assert check("₹2026", tools=tools).problems == ["ungrounded_amount:2026"]


def test_bare_large_numbers_checked_small_counts_and_percent_allowed() -> None:
    assert check("रमेश का बकाया 14,840 है").ok
    assert check("रमेश का बकाया 14,800 है").problems == ["ungrounded_number:14800"]
    assert check("आज 3 एंट्री और 2 लॉट खुले हैं, कमीशन 6%").ok


def test_numeric_types_in_tool_results() -> None:
    tools = [{"a": 1484000, "b": Decimal("960.00"), "c": 200.0, "flag": True}]
    assert check("₹14,840; ₹960; ₹200").ok
    assert check("₹14,840; ₹960; ₹2", tools=tools).ok
    assert check("₹1", tools=tools).problems == ["ungrounded_amount:1"]


def test_deterministic_and_deduplicated() -> None:
    reply = "₹14,800 और फिर ₹14,800"
    first = check(reply)
    assert first == check(reply)
    assert first.problems == ["ungrounded_amount:14800"]


def test_explain_mentions_each_problem() -> None:
    problems = [
        "ungrounded_amount:14800",
        "negative_amount:14840",
        "unknown_ref:R-0007",
        "claims_record_without_commit",
    ]
    text = explain(problems)
    assert "14800" in text and "14840" in text and "R-0007" in text
    assert "Nothing was recorded" in text
    assert "\n" not in text
    assert explain([]) == ""
