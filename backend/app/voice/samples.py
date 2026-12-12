"""Fixed fictional Hinglish sample inputs for sample workspaces. They are typed text, never presented as speech."""

from __future__ import annotations

SAMPLE_LABEL = "Fictional sample input (not a real recording)"

SAMPLE_UTTERANCES: dict[str, dict[str, str]] = {
    # Arrivals come first: a new sample business has no lots, and the sales below sell from these lots.
    "arrival_tomato": {
        "text": "Aaj Ramesh 40 crate tamatar laaya, bhaada 400 rupaye",
        "description": "Arrival: Ramesh brings 40 crates of tomato, ₹400 transport. Try this first.",
    },
    "arrival_onion": {
        "text": "Aaj Suresh 20 bori pyaz laaya, bhaada 300 rupaye, hamali 100 rupaye",
        "description": "Arrival: Suresh brings 20 bags of onion, ₹300 transport and ₹100 labour.",
    },
    "golden_sale": {
        "text": "Ramesh ka tamatar, barah crate, teen sau chalees, Salim bhai, udhaar",
        "description": "Credit sale: 12 crates of tomato at ₹340 to Salim bhai.",
    },
    "sale_missing_rate": {
        "text": "Ramesh ka tamatar, das crate, Salim bhai, udhaar",
        "description": "Sale without a rate: the assistant asks only for the rate.",
    },
    "cash_sale": {
        "text": "Suresh ka pyaz, paanch bori, do sau bees, Salim bhai, nakad",
        "description": "Cash sale: 5 bags of onion at ₹220.",
    },
    "new_buyer": {
        "text": "Naya buyer banao, Kamal Fruit Company, Azadpur",
        "description": "Proposes creating a new fictional buyer.",
    },
}


def list_samples() -> list[dict[str, str]]:
    return [
        {"sample_id": k, "text": v["text"], "description": v["description"], "label": SAMPLE_LABEL}
        for k, v in SAMPLE_UTTERANCES.items()
    ]
