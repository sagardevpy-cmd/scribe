#!/usr/bin/env python3
"""Black-box voice-first mandi business day against a running TradeScribe stack (D40, D41).

Every business record starts as an assistant note (typed fallback or real audio). Under D41 a complete,
unambiguous note is recorded automatically (the server confirms through the same confirm controller) and listed on
`job.recorded[]`; incomplete or ambiguous notes get a question and no receipt. Only an owner party merge needs one
explicit confirm. Each step then checks the read APIs against amounts computed independently here (integer paise,
ROUND_HALF_UP line amounts, cumulative whole-rupee farmer commission posted as deltas).

Data is synthetic: a fresh email/password user and a fresh business per run. Speech and interpretation calls are
real (Sarvam, Gemini) when the stack has keys. Nothing here is mocked.

Usage (from backend/ so httpx comes from the backend venv):
    uv run python -I ../scripts/voice-day-e2e.py --base http://localhost:18090 [--audio | --audio-all]
Exit status is non-zero when any step fails.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from zoneinfo import ZoneInfo

import httpx

TERMINAL_STAGES = ("drafted", "clarification", "answered", "rejected", "failed")
JOB_TIMEOUT_S = 180
RESUME_WAIT_S = 75
AUTO_RECORD_GRACE_S = 12
INITIAL_WAIT_S = 6
KOLKATA = ZoneInfo("Asia/Kolkata")

COMMISSION_PERCENT = Decimal("6")
LABOUR_RATE_RUPEES = Decimal("5.00")
CHARGES = {
    "commission": {"payer": "farmer", "farmer_percent": "6", "buyer_percent": "0"},
    "labour": {"basis": "per_unit", "payer": "farmer", "rate_rupees": "5.00", "unit": "crate"},
    # Default: transport not mentioned in the notes. --transport per_lot switches to per_lot_confirmed.
    "transport": {"basis": "none", "payer": "farmer"},
}

ALIASES = {
    "ramesh": ("ramesh", "रमेश"),
    "vighnesh": ("vighnesh", "vignesh", "vighnes", "vighanesh", "विघ्नेश", "विग्नेश", "विघनेश"),
    "ganesh": ("ganesh", "गणेश"),
    "suresh": ("suresh", "सुरेश"),
    "farhan": ("farhan", "फरहान", "farahan"),
    "mohan_co": ("company", "कंपनी", "kampani", "co."),
    "mohan_fruits": ("fruits", "फ्रूट्स", "फ्रूट्‌स"),
}
CROP_ALIASES = ("tomato", "टमाटर", "टोमेटो", "tamatar")

NOTES = {
    "register": (
        "आज 3 फार्मर्स आए हैं, रमेश, विघ्नेश और गणेश। रमेश 40 क्रेट टमाटर, विघ्नेश 20 क्रेट टमाटर, "
        "गणेश 50 क्रेट्स टोमेटो। ये रजिस्टर करो"
    ),
    "sale_new_buyer": "रमेश वाले टमाटर में से 20 क्रेट सुरेश ट्रेडर्स को 500 रुपये क्रेट उधार",
    "sale_existing_buyer": "विघ्नेश वाले टमाटर में से 10 क्रेट सुरेश ट्रेडर्स को 450 रुपये क्रेट उधार",
    "ambiguous_sale": "गणेश वाले टमाटर में से 5 क्रेट सुरेश ट्रेडर्स को उधार",
    "ambiguous_answer": "450 रुपये क्रेट",
    "collection": "सुरेश ट्रेडर्स से 5000 रुपये नकद मिले",
    "collection_upi": "सुरेश ट्रेडर्स से 1000 रुपये UPI में मिले",
    "voice_undo": "pichli entry galat hai, hata do",
    "collection_bank": "सुरेश ट्रेडर्स से 2000 रुपये बैंक में मिले",
    "cost": "रमेश के लॉट पर 200 रुपये हमाली दी, नकद",
    "correction": "विघ्नेश वाले टमाटर की सुरेश ट्रेडर्स वाली बिक्री 10 नहीं 8 क्रेट थी, इसे ठीक करो",
    "settlement": "विघ्नेश का टमाटर वाला लॉट सेटल करो",
    "patti_unsettled": "रमेश की पट्टी बनाओ",
    "patti": "रमेश के टमाटर लॉट की पट्टी बनाओ",
    "payout": "रमेश को 9200 रुपये नकद दे दिए",
    "return": "रमेश के बचे हुए 20 क्रेट टमाटर किसान को वापस कर दिए",
    "close": "रमेश का टमाटर वाला लॉट बंद करो",
    "carry": "विघ्नेश और गणेश का बचा हुआ टमाटर कल के लिए आगे ले जाओ",
    "query": "आज का हिसाब बताओ",
    # TESTING.md, line by line in natural Hindi
    "ug_register": (
        "आज 3 किसान आए: रमेश, विग्नेश और गणेश। रमेश 40 क्रेट टमाटर लाया, विग्नेश 20 क्रेट और गणेश 50 क्रेट। "
        "इन्हें रजिस्टर करो।"
    ),
    "ug_2": (
        "रमेश का पूरा लॉट बिक गया, सारे 40 क्रेट, फरहान को 400 रुपये क्रेट के भाव से उधार में। मेरी पट्टी बना दो। "
        "किसान को कितना देना है?"
    ),
    "ug_1b": "माफ़ करना, गणेश 50 नहीं, 55 क्रेट लाया था।",
    "arrival_below_sold": "माफ़ करना, रमेश 40 नहीं, सिर्फ 15 क्रेट टमाटर लाया था।",
    "ug_3": "विग्नेश के 10 क्रेट टमाटर सुरेश ट्रेडर्स को 500 रुपये क्रेट उधार बेचो।",
    "ug_4": "सुरेश ट्रेडर्स वाली बिक्री 10 नहीं, 8 क्रेट की थी। इसे ठीक करो।",
    "ug_5": "सुरेश ट्रेडर्स ने 3000 रुपये नकद दिए।",
    "ug_6": "गणेश के 5 क्रेट टमाटर सुरेश ट्रेडर्स को उधार बेचो।",
    "ug_7": "450 रुपये क्रेट।",
    "ug_8": "रमेश को 5000 रुपये नकद दिए।",
    "ug_9": "गणेश को 500 रुपये एडवांस नकद दिया।",
    "ug_10": "पिछली एंट्री गलत थी, उसे हटा दो।",
    "ug_11": "सुरेश ट्रेडर्स पर कितना बाकी है?",
    "ug_12": "विग्नेश को कितना देना है?",
    "ug_13": "आज का हिसाब बताओ।",
    "ug_14": "विग्नेश और गणेश के बचे हुए टमाटर कल के लिए आगे ले जाओ।",
    "ug_15": "आज का दिन बंद करो।",
    "pura_lot": (
        "ओ रमेश का पूरा क्रेट्स सेल हो गया, ओ कितना? ओ 40 का, 40 क्रेट्स सेल हो गया। फरहान को एक क्रेट के लिए "
        "400 रुपये, ओ फरहान को ओ मेरे को पट्टी करके दे दो। फार्मर को कितना देना है?"
    ),
    "two_buyers": "दो नए खरीदार जोड़ो: मोहन फ्रूट कंपनी, आज़ादपुर और मोहन फ्रूट्स, आज़ादपुर",
    "merge": "मोहन फ्रूट कंपनी और मोहन फ्रूट्स एक ही हैं, मर्ज करो",
    "merge_keep": "मोहन फ्रूट कंपनी को रखो",
    "transport_answer": "सब का 0",
    "day_close": "आज का दिन बंद करो",
}


class StepError(Exception):
    pass


def rupees(paise: int) -> str:
    sign = "-" if paise < 0 else ""
    p = abs(paise)
    return f"{sign}Rs {p // 100}.{p % 100:02d}"


def line_paise(qty: str, rate_rupees: str) -> int:
    return int((Decimal(qty) * Decimal(rate_rupees) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def cumulative_fee_paise(gross_paise: int) -> int:
    """Whole-rupee commission on the lot's cumulative gross, ROUND_HALF_UP; each sale posts the delta."""
    rupee = (Decimal(gross_paise) / 100 * COMMISSION_PERCENT / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP)
    return int(rupee) * 100


def today() -> str:
    return datetime.now(KOLKATA).date().isoformat()


def text_of(*values: Any) -> str:
    out: list[str] = []
    for v in values:
        if isinstance(v, list):
            out.extend(str(x) for x in v)
        elif v:
            out.append(str(v))
    return " ".join(out).lower()


def names(obj: dict[str, Any]) -> str:
    return text_of(obj.get("display_name"), obj.get("original_script_name"), obj.get("aliases"))


def is_person(obj: dict[str, Any], key: str) -> bool:
    t = names(obj)
    return any(a in t for a in ALIASES[key])


def dec_eq(a: Any, b: str) -> bool:
    try:
        return Decimal(str(a)) == Decimal(b)
    except Exception:
        return False


MINUS = re.compile(r"(?<![A-Za-z0-9])[-\u2212]\s*(?:\u20b9|rs\.?\s*)?\d", re.IGNORECASE)
DIRECTION = ("देना", "देने", "देय", "dena", "dene", "payable", "to pay", "pay ", "owe", "due to")


def net_reply_problem(text: str, want_paise: int) -> str | None:
    """The reply must state the farmer's net payable amount, with a direction word and without a minus sign."""
    rupee = want_paise // 100
    plain = text.replace("\u20b9", " ")
    if not any(f in plain for f in (f"{rupee:,}", str(rupee))):
        return f"amount Rs {rupee:,} not stated"
    if MINUS.search(text):
        return "contains a minus sign"
    if not any(w in text.lower() for w in DIRECTION):
        return "no direction word (dena / payable / owe)"
    if not any(a in text.lower() for a in ALIASES["ramesh"] + ("farmer", "किसान", "फार्मर", "kisan")):
        return "does not say who is paid"
    return None


ASK_WORDS = ("?", "बताइए", "बताएं", "बताओ", "बताना", "जानना", "please tell", "please say", "which", "कौन", "कितने",
             "क्या")


def asked(job: dict[str, Any], topic: tuple[str, ...] = ()) -> str:
    """The question the assistant asked: the structured clarification, or (D42) a model reply that asks.
    Returns "" when no question was asked (or it is not about `topic`)."""
    q = (job.get("clarification") or {}).get("question") or ""
    if not q:
        reply = job.get("reply") or ""
        q = reply if any(w in reply.lower() for w in ASK_WORDS) else ""
    if q and topic and not any(w in q.lower() for w in topic):
        return ""
    return q


RECEIVE = ("लेना", "लेने", "बाकी", "बकाया", "receive", "owe", "due", "देने हैं", "देना है", "dena hai", "lena")
ESTIMATE = ("estimate", "अनुमान", "provisional", "settle", "सेटल", "तय नहीं", "अंतिम नहीं")


def figures_problem(text: str, amounts_paise: list[int], words: tuple[str, ...] = ()) -> str | None:
    """Every amount must appear (as 1,234 or 1234), no minus sign, and one of `words` if given."""
    plain = text.replace("\u20b9", " ")
    for paise in amounts_paise:
        r = paise // 100
        if not any(f in plain for f in (f"{r:,}", str(r))):
            return f"Rs {r:,} not stated"
    if MINUS.search(text):
        return "contains a minus sign"
    if words and not any(w in text.lower() for w in words):
        return f"none of {list(words)} in the reply"
    return None


# ------------------------------------------------------------------ independent expected book


@dataclass
class Book:
    """Expected state, computed only from the business rules (never from server responses)."""

    lots: dict[str, dict[str, Any]] = field(default_factory=dict)  # person -> {received, available, status, ...}
    sales: dict[str, dict[str, Any]] = field(default_factory=dict)  # label -> {lot, buyer, qty, rate, mode}
    collections: dict[str, int] = field(default_factory=dict)
    payouts: dict[str, int] = field(default_factory=dict)
    cash: int = 0
    labour_paid: int = 0
    labour_rate: Decimal = LABOUR_RATE_RUPEES
    advances: dict[str, int] = field(default_factory=dict)

    def arrival(self, farmer: str, qty: str) -> None:
        self.lots[farmer] = {"received": Decimal(qty), "returned": Decimal(0), "status": "open", "carried": False}

    def labour(self, farmer: str) -> int:
        return line_paise(str(self.lots[farmer]["received"]), str(self.labour_rate))

    def lot_gross(self, farmer: str) -> int:
        return sum(line_paise(s["qty"], s["rate"]) for s in self.sales.values() if s["lot"] == farmer)

    def lot_fee(self, farmer: str) -> int:
        return cumulative_fee_paise(self.lot_gross(farmer))

    def available(self, farmer: str) -> Decimal:
        lot = self.lots[farmer]
        sold = sum(Decimal(s["qty"]) for s in self.sales.values() if s["lot"] == farmer)
        return lot["received"] - sold - lot["returned"]

    def farmer_payable(self, farmer: str) -> int:
        if farmer not in self.lots:
            return 0
        return self.lot_gross(farmer) - self.lot_fee(farmer) - self.labour(farmer) - self.payouts.get(farmer, 0)

    def buyer_receivable(self, buyer: str) -> int:
        credit = sum(
            line_paise(s["qty"], s["rate"])
            for s in self.sales.values()
            if s["buyer"] == buyer and s["mode"] == "credit"
        )
        return max(0, credit - self.collections.get(buyer, 0))

    def party_credit(self, buyer: str) -> int:
        """Money received beyond the buyer's dues is held as party credit, never a negative receivable."""
        credit = sum(
            line_paise(s["qty"], s["rate"])
            for s in self.sales.values()
            if s["buyer"] == buyer and s["mode"] == "credit"
        )
        return max(0, self.collections.get(buyer, 0) - credit)

    def commission(self) -> int:
        return sum(self.lot_fee(f) for f in self.lots)

    def labour_payable(self) -> int:
        return sum(self.labour(f) for f in self.lots) - self.labour_paid


# ------------------------------------------------------------------ HTTP client


class Api:
    def __init__(self, base: str, verbose: bool):
        self.base = base.rstrip("/")
        self.http = httpx.Client(base_url=self.base, timeout=90.0, follow_redirects=False)
        self.ws: str | None = None
        self.verbose = verbose

    def csrf(self) -> str:
        if "ts_csrf" not in self.http.cookies:
            self.http.get("/api/config")
        token = self.http.cookies.get("ts_csrf")
        if not token:
            raise StepError("no ts_csrf cookie after GET /api/config")
        return token

    def req(self, method: str, path: str, *, json_body: Any = None, files: Any = None, data: Any = None,
            ws: bool = True, expect: tuple[int, ...] = (200, 201, 202, 204)) -> httpx.Response:
        headers = {"Accept": "application/json"}
        if ws and self.ws:
            headers["X-Workspace-Id"] = self.ws
        if method != "GET":
            headers["X-CSRF-Token"] = self.csrf()
            headers["Origin"] = self.base
        r = self.http.request(method, path, json=json_body, files=files, data=data, headers=headers)
        if self.verbose:
            print(f"    {method} {path} -> {r.status_code}", file=sys.stderr)
        if expect and r.status_code not in expect:
            raise StepError(f"{method} {path} -> {r.status_code}: {r.text[:500]}")
        return r

    def get(self, path: str, **kw: Any) -> Any:
        return self.req("GET", path, **kw).json()

    def post(self, path: str, body: Any = None, **kw: Any) -> Any:
        r = self.req("POST", path, json_body=body, **kw)
        return r.json() if r.content else None


# ------------------------------------------------------------------ audio


def ffmpeg_path() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg  # type: ignore[import-not-found]

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def synthesize(text: str, workdir: str) -> tuple[bytes, str, str]:
    """macOS `say -v Lekha` (Hindi) -> AIFF -> ogg/opus via ffmpeg (16 kHz mono WAV if opus is unavailable)."""
    if not shutil.which("say"):
        raise StepError("--audio needs macOS `say`")
    stem = os.path.join(workdir, f"note-{uuid.uuid4().hex[:8]}")
    subprocess.run(["say", "-v", "Lekha", "-o", stem + ".aiff", text], check=True, timeout=60)
    ff = ffmpeg_path()
    if ff:
        r = subprocess.run(
            [ff, "-hide_banner", "-loglevel", "error", "-y", "-i", stem + ".aiff", "-ac", "1", "-ar", "16000",
             "-c:a", "libopus", "-b:a", "32k", stem + ".ogg"],
            capture_output=True, timeout=60,
        )
        if r.returncode == 0:
            with open(stem + ".ogg", "rb") as fh:
                return fh.read(), "note.ogg", "audio/ogg"
    subprocess.run(
        ["say", "-v", "Lekha", "--data-format=LEI16@16000", "--channels=1", "-o", stem + ".wav", text],
        check=True, timeout=60,
    )
    with open(stem + ".wav", "rb") as fh:
        return fh.read(), "note.wav", "audio/wav"


# ------------------------------------------------------------------ draft expectations


@dataclass
class Expect:
    """One record the step expects. `check` returns a problem string or None. `confirm` True marks the only kind
    that still needs an explicit confirm (owner party merge); everything else must be recorded automatically."""

    label: str
    kind: str
    check: Callable[[dict[str, Any]], str | None]
    on_confirm: Callable[[dict[str, Any]], None] | None = None
    confirm: bool = False


@dataclass
class Row:
    step: str
    ok: bool
    expected: str
    actual: str
    kinds: list[str]


class Day:
    def __init__(self, api: Api, audio: str, workdir: str, transport: str = "none", labour: bool = True):
        self.api = api
        self.labour = labour  # False: onboarding "No labour charge" (TESTING.md)
        self.transport = transport  # none | per_lot
        self.transport_answer = NOTES["transport_answer"]
        self.book = Book(labour_rate=LABOUR_RATE_RUPEES if labour else Decimal(0))
        self.audio = audio  # none | register | all
        self.workdir = workdir
        self.rows: list[Row] = []
        self.parties: dict[str, dict[str, Any]] = {}  # person -> Party
        self.lot_ids: dict[str, str] = {}  # person -> lot id
        self.sale_ids: dict[str, str] = {}  # label -> sale id
        self.all_drafts: set[str] = set()
        self.conversation_id: str | None = None
        self.event_cursor = "0"
        self.transcripts: list[tuple[str, str]] = []
        self.step_jobs: list[str] = []
        self.step_texts: list[str] = []
        self.confirmed_here: set[str] = set()
        self.processed: set[str] = set()
        self.sends: dict[str, tuple[str, str, str]] = {}  # step -> (client_request_id, text, job_id)
        self.records: dict[str, dict[str, Any]] = {}  # label -> {"draft", "receipt"} of matched records

    # -------------------------------------------------------------- plumbing

    def signup_and_business(self) -> None:
        api = self.api
        tag = uuid.uuid4().hex[:10]
        email = f"e2e-voice-{tag}@example.com"
        password = f"Mandi-E2E-{uuid.uuid4().hex[:12]}!"
        api.get("/api/health")
        me = api.post("/api/auth/signup", {"email": email, "password": password,
                                           "display_name": "E2E Voice Tester (synthetic)"}, ws=False)
        if me["memberships"]:
            raise StepError(f"fresh signup already has memberships: {me['memberships']}")
        api.post("/api/auth/logout", ws=False)
        api.http.cookies.clear()
        me = api.post("/api/auth/login", {"email": email, "password": password}, ws=False)
        ws = api.post("/api/workspaces", {
            "business_name": f"E2E Voice Mandi {tag} (synthetic)",
            "mandi_city": "Azadpur, Delhi",
            "shop_ref": None,
            "configuration": "commission_agent",
            "preferred_language": "hi",
            "day_close_reminder_time": "20:00",
            "charges": {
                **CHARGES,
                "labour": CHARGES["labour"] if self.labour else {"basis": "none", "payer": None},
                "transport": {"basis": "per_lot_confirmed", "payer": "farmer"} if self.transport == "per_lot"
                else {"basis": "none", "payer": None},
            },
        }, ws=False)
        api.ws = ws["id"]
        me = api.get("/api/auth/me", ws=False)
        roles = [m["role_preset"] for m in me["memberships"] if m["workspace_id"] == api.ws]
        if roles != ["owner"]:
            raise StepError(f"owner membership missing after workspace create: {me['memberships']}")
        self.row("signup + login + business", True, "201 signup, 200 login, 201 workspace, owner",
                 f"user {email}, workspace {api.ws[:8]}", [])

    def row(self, step: str, ok: bool, expected: str, actual: str, kinds: list[str]) -> None:
        self.rows.append(Row(step, ok, expected, actual, kinds))
        print(f"{'PASS' if ok else 'FAIL'}  {step}: {actual}", flush=True)

    def send(self, step: str, text: str) -> dict[str, Any]:
        crid = f"e2e-{step.split()[0]}-{uuid.uuid4().hex}"
        if self.audio == "all" or (self.audio == "register" and step.startswith("1 ")):
            data, name, mime = synthesize(text, self.workdir)
            ack = self.api.post("/api/messages/audio", None, files={"file": (name, data, mime)},
                                data={"client_request_id": crid})
        else:
            ack = self.api.post("/api/messages/text", {"client_request_id": crid, "text": text})
        if ack.get("state") != "received" or not ack.get("job_id"):
            raise StepError(f"intake ack not durable-received: {ack}")
        self.conversation_id = ack["conversation_id"]
        self.step_jobs.append(ack["job_id"])
        self.sends[step] = (crid, text, ack["job_id"])
        job = self.poll(ack["job_id"])
        if job.get("transcript"):
            self.transcripts.append((step, job["transcript"]["text"]))
        return job

    def poll(self, job_id: str) -> dict[str, Any]:
        deadline = time.monotonic() + JOB_TIMEOUT_S
        while True:
            job = self.api.get(f"/api/jobs/{job_id}")
            if job["stage"] in TERMINAL_STAGES:
                return job
            if time.monotonic() > deadline:
                raise StepError(f"job {job_id} not terminal after {JOB_TIMEOUT_S}s: stage={job['stage']} "
                                f"state={job['state']} error={job.get('error')}")
            time.sleep(1.0)

    def event_drafts(self) -> list[str]:
        if not self.conversation_id:
            return []
        out: list[str] = []
        while True:
            page = self.api.get(f"/api/conversations/{self.conversation_id}/events?cursor={self.event_cursor}")
            for ev in page["items"]:
                body = ev.get("body") or {}
                if ev["kind"] == "draft" and body.get("draft_id"):
                    out.append(body["draft_id"])
                elif ev["kind"] in ("assistant", "clarification") and (body.get("text") or body.get("question")):
                    self.step_texts.append(body.get("text") or body.get("question"))
            if not page["items"] or page["next_cursor"] == self.event_cursor:
                break
            self.event_cursor = page["next_cursor"]
        return out

    def confirm(self, d: dict[str, Any], key: str | None = None) -> dict[str, Any]:
        key = key or f"e2e-confirm-{uuid.uuid4().hex}"
        out = self.api.post(f"/api/drafts/{d['id']}/confirm",
                            {"revision": d["revision"], "preview_hash": d["preview_hash"], "idempotency_key": key})
        out["idempotency_key"] = key
        return out

    def cancel(self, draft_id: str) -> None:
        self.api.req("POST", f"/api/drafts/{draft_id}/cancel", json_body={}, expect=())

    def http_undo(self, draft_id: str, key: str | None = None) -> httpx.Response:
        key = key or f"e2e-undo-{uuid.uuid4().hex}"
        r = self.api.http.post(
            f"/api/workspaces/{self.api.ws}/receipts/{draft_id}/undo", json={},
            headers={"X-Workspace-Id": self.api.ws or "", "X-CSRF-Token": self.api.csrf(), "Origin": self.api.base,
                     "Idempotency-Key": key, "Accept": "application/json"},
        )
        return r

    # -------------------------------------------------------------- generic voice step

    def voice_step(self, step: str, text: str, expects: list[Expect], *, verify: Callable[[], list[str]],
                   expected: str, wait_more: float = RESUME_WAIT_S,
                   read_only: Callable[[dict[str, Any]], list[str]] | None = None,
                   before_confirm: Callable[[dict[str, Any]], list[str]] | None = None,
                   post_check: Callable[[dict[str, Any]], list[str]] | None = None,
                   keep_open: bool = False, extra_jobs: tuple[str, ...] = ()) -> None:
        kinds: list[str] = []
        problems: list[str] = []
        self.step_jobs = []
        self.step_texts = []
        try:
            job = self.send(step, text)
            self.step_jobs += [j for j in extra_jobs if j not in self.step_jobs]
            if job["stage"] in ("failed", "rejected"):
                problems.append(f"job {job['stage']}: {job.get('error')}")
            if before_confirm is not None:
                problems.extend(before_confirm(job))
            remaining = list(expects)
            final: set[str] = set()
            open_since: dict[str, float] = {}
            entries: dict[str, dict[str, Any]] = {}
            matched: list[dict[str, Any]] = []
            # Records normally arrive with the terminal job; a recorded party can resume parked entries later.
            idle_until = time.monotonic() + INITIAL_WAIT_S
            while True:
                jobs = [self.api.get(f"/api/jobs/{j}") for j in self.step_jobs]
                job = jobs[0]
                ids: list[str] = []
                for jb in jobs:
                    for r in jb.get("recorded") or []:
                        if r.get("draft_id"):
                            entries[r["draft_id"]] = r
                            ids.append(r["draft_id"])
                    ids += jb["draft_ids"] + [d["id"] for d in jb.get("drafts") or []]
                ids += self.event_drafts()
                batch = []
                for did in dict.fromkeys(ids):
                    if did not in final and did not in self.processed:
                        self.all_drafts.add(did)
                        batch.append(self.api.get(f"/api/drafts/{did}"))
                # Recorded entries in the order they were recorded (parties before what depends on them).
                batch.sort(key=lambda d: ((d.get("receipt") or {}).get("created_at") or "~", d.get("created_at") or ""))
                progressed = False
                for d in batch:
                    if self.process(d, remaining, problems, kinds, matched, open_since):
                        final.add(d["id"])
                        self.processed.add(d["id"])
                        progressed = True
                if progressed:
                    idle_until = time.monotonic() + wait_more
                if not remaining and not (set(open_since) - final):
                    break
                if time.monotonic() > idle_until:
                    break
                time.sleep(1.5)
            for did in set() if keep_open else set(open_since) - final:
                d = self.api.get(f"/api/drafts/{did}")
                if d["status"] in ("awaiting_confirmation", "blocked"):
                    missing = (d.get("preview") or {}).get("missing_fields")
                    if expects:
                        problems.append(f"{d['kind']} left {d['status']} (missing={missing}); cancelled")
                    kinds.append(f"{d['kind']}:held(cancelled)")
                    self.cancel(did)
            for e in remaining:
                problems.append(f"missing record: {e.label}")
            if remaining and job.get("parked"):
                problems.append(f"still parked: {[p.get('summary') for p in job['parked']]}")
            for d in matched:
                problems.extend(self.check_entry(d, entries.get(d["id"])))
            saved = [k for k in kinds if k.endswith((":recorded", ":confirmed", ":script-confirmed"))]
            if not expects and saved:
                problems.append(f"read-only step recorded entries: {saved}")
            reply = job.get("reply") or (job.get("clarification") or {}).get("question")
            if expects and matched and not job.get("reply"):
                problems.append("job recorded entries but has no server reply text")
            if problems and reply:
                problems.append(f"assistant said: {reply!r}")
            if post_check is not None and not remaining:
                problems.extend(post_check(job))
            if not expects:
                if not reply:
                    problems.append("no reply text for the read-only note")
                if read_only is not None:
                    problems.extend(read_only(job))
            problems.extend(verify())
        except StepError as exc:
            problems.append(str(exc))
        actual = "; ".join(problems) if problems else "as expected"
        self.row(step, not problems, expected, actual, kinds)

    def match(self, d: dict[str, Any], remaining: list[Expect]) -> tuple[Expect | None, str]:
        reasons = []
        for e in remaining:
            if e.kind != d["kind"]:
                continue
            why = e.check(d)
            if why is None:
                return e, ""
            reasons.append(f"{e.label}: {why}")
        return None, "; ".join(reasons) if reasons else "kind not expected in this step"

    def process(self, d: dict[str, Any], remaining: list[Expect], problems: list[str], kinds: list[str],
                matched: list[dict[str, Any]], open_since: dict[str, float]) -> bool:
        """Handle one draft seen in this step. Returns True once it needs no further attention."""
        status, kind = d["status"], d["kind"]
        summary = (d.get("preview") or {}).get("summary")
        if status == "committed":
            chosen, why = self.match(d, remaining)
            kinds.append(f"{kind}:recorded")
            if chosen is None:
                r = self.http_undo(d["id"])
                problems.append(f"unexpected recorded {kind} ({summary!r}): {why}; HTTP undo -> {r.status_code}")
                return True
            if chosen.confirm and d["id"] not in self.confirmed_here:
                problems.append(f"{chosen.label}: recorded without the explicit owner confirm D41 requires")
            remaining.remove(chosen)
            matched.append(d)
            self.records[chosen.label] = {"draft": d, "receipt": d.get("receipt")}
            if chosen.on_confirm:
                chosen.on_confirm({"draft": d, "receipt": d.get("receipt")})
            return True
        if status == "awaiting_confirmation":
            chosen, why = self.match(d, remaining)
            if chosen is not None and chosen.confirm:
                out = self.confirm(d)
                self.confirmed_here.add(d["id"])
                kinds.append(f"{kind}:confirmed")
                remaining.remove(chosen)
                self.records[chosen.label] = out
                if chosen.on_confirm:
                    chosen.on_confirm(out)
                return True
            first = open_since.setdefault(d["id"], time.monotonic())
            if time.monotonic() - first < AUTO_RECORD_GRACE_S:
                return False
            if chosen is None:
                problems.append(f"unexpected {kind} draft ({summary!r}): {why}; cancelled")
                self.cancel(d["id"])
                kinds.append(f"{kind}:cancelled")
                return True
            # Not auto-recorded: a D41 failure. Confirm it so the rest of the day still runs, and say so.
            problems.append(f"{chosen.label}: complete draft NOT auto-recorded (script confirmed it to continue)")
            out = self.confirm(d)
            kinds.append(f"{kind}:script-confirmed")
            remaining.remove(chosen)
            self.records[chosen.label] = out
            if chosen.on_confirm:
                chosen.on_confirm(out)
            return True
        if status == "blocked":
            open_since.setdefault(d["id"], time.monotonic())
            return False
        return True  # cancelled / superseded / expired

    def check_entry(self, d: dict[str, Any], entry: dict[str, Any] | None) -> list[str]:
        """The job.recorded[] row must describe the committed draft it names."""
        label = f"{d['kind']} {(d.get('receipt') or {}).get('short_ref')}"
        if entry is None:
            return [f"{label} recorded but not listed in job.recorded[]"]
        out: list[str] = []
        p = d["payload"]
        if entry.get("kind") != d["kind"]:
            out.append(f"{label}: recorded[].kind {entry.get('kind')}")
        if d.get("receipt") and entry.get("receipt_ref") != d["receipt"].get("short_ref"):
            out.append(f"{label}: recorded[].receipt_ref {entry.get('receipt_ref')}")
        if not entry.get("summary"):
            out.append(f"{label}: recorded[].summary empty")
        if d["kind"] == "sale":
            if not dec_eq(entry.get("quantity"), str(p.get("quantity"))) or \
                    not dec_eq(entry.get("rate"), str(p.get("rate_rupees"))):
                out.append(f"{label}: recorded[] {entry.get('quantity')} x {entry.get('rate')}")
            if str(entry.get("amount_paise")) != str(line_paise(str(p["quantity"]), str(p["rate_rupees"]))):
                out.append(f"{label}: recorded[].amount_paise {entry.get('amount_paise')}")
            if entry.get("payment_mode") != p.get("payment_mode"):
                out.append(f"{label}: recorded[].payment_mode {entry.get('payment_mode')}")
        elif d["kind"] in ("collection", "payout", "cost_payment", "advance"):
            if str(entry.get("amount_paise")) != str(p.get("amount_paise")):
                out.append(f"{label}: recorded[].amount_paise {entry.get('amount_paise')}")
        elif d["kind"] in ("lot_intake", "lot_arrival"):
            if not dec_eq(entry.get("quantity"), str(p.get("quantity"))):
                out.append(f"{label}: recorded[].quantity {entry.get('quantity')}")
        return out

    # -------------------------------------------------------------- read-side verification

    def find_party(self, person: str, role: str) -> dict[str, Any] | None:
        items = self.api.get(f"/api/parties?role={role}")["items"]
        hits = [p for p in items if is_person(p, person)]
        return hits[0] if len(hits) == 1 else None

    def balances(self, person: str) -> dict[str, str]:
        return self.api.get(f"/api/parties/{self.parties[person]['id']}/balances")["balances"]

    def check_lots(self) -> list[str]:
        out: list[str] = []
        lots = {lot["id"]: lot for lot in self.api.get("/api/lots")["items"]}
        for person, exp in self.book.lots.items():
            lid = self.lot_ids.get(person)
            lot = lots.get(lid) if lid else None
            if lot is None:
                out.append(f"lot for {person} not found")
                continue
            want_avail = str(self.book.available(person))
            if not dec_eq(lot["received_quantity"], str(exp["received"])):
                out.append(f"{lot['short_ref']} received {lot['received_quantity']} != {exp['received']}")
            if not dec_eq(lot["available_quantity"], want_avail):
                out.append(f"{lot['short_ref']} available {lot['available_quantity']} != {want_avail}")
            if lot["status"] != exp["status"]:
                out.append(f"{lot['short_ref']} status {lot['status']} != {exp['status']}")
        return out

    def check_money(self) -> list[str]:
        out: list[str] = []
        b = self.book
        for person in ("ramesh", "vighnesh", "ganesh"):
            if person in self.parties and person in b.lots:
                bal = self.balances(person)
                got = int(bal["farmer_payable_paise"])
                if got != b.farmer_payable(person):
                    out.append(f"{person} farmer_payable {rupees(got)} != {rupees(b.farmer_payable(person))}")
                if int(bal["farmer_advance_paise"]) != b.advances.get(person, 0):
                    out.append(f"{person} farmer_advance {rupees(int(bal['farmer_advance_paise']))} != "
                               f"{rupees(b.advances.get(person, 0))}")
        buyers = sorted(({x["buyer"] for x in b.sales.values()} | set(b.collections)) & set(self.parties))
        for buyer in buyers:
            bal = self.balances(buyer)
            for key, want in (("buyer_receivable_paise", b.buyer_receivable(buyer)),
                              ("party_credit_paise", b.party_credit(buyer))):
                if int(bal[key]) != want:
                    out.append(f"{buyer} {key[:-6]} {rupees(int(bal[key]))} != {rupees(want)}")
        s = self.api.get("/api/reports/day-summary")
        pairs = [
            ("commission_accrued", int(s["commission_accrued_paise"]), b.commission()),
            ("sales_gross", int(s["sales"]["full_settlement"]["gross_paise"]),
             sum(line_paise(x["qty"], x["rate"]) for x in b.sales.values())),
            ("labour_payable", int(s["closing"]["labour_payable_paise"]), b.labour_payable()),
            ("buyer_dues", int(s["closing"]["buyer_dues_paise"]), sum(b.buyer_receivable(x) for x in buyers)),
            ("party_credit", int(s["closing"]["party_credit_paise"]), sum(b.party_credit(x) for x in buyers)),
            ("farmer_payable_total", int(s["closing"]["farmer_payable_paise"]),
             sum(b.farmer_payable(f) for f in b.lots)),
        ]
        pairs.append(("farmer_advances_total", int(s["closing"]["farmer_advances_paise"]), sum(b.advances.values())))
        cash = self.api.get("/api/reports/cash-position")["accounts"]["cash"]
        pairs.append(("cash_position", int(cash["position_paise"]), b.cash))
        for name, got, want in pairs:
            if got != want:
                out.append(f"{name} {rupees(got)} != {rupees(want)}")
        return out

    def check_all(self) -> list[str]:
        return self.check_lots() + self.check_money()

    # -------------------------------------------------------------- the day

    def settle_expect(self, person: str) -> Expect:
        b = self.book
        def check(d: dict[str, Any]) -> str | None:
            p, pv = d["payload"], d.get("preview") or {}
            if p.get("subject") == "lot" and p.get("lot_id") != self.lot_ids.get(person):
                return f"lot_id {p.get('lot_id')}"
            if p.get("subject") == "farmer_day" and \
                    p.get("farmer_id") != (self.parties.get(person) or {}).get("id"):
                return f"farmer_id {p.get('farmer_id')}"
            want = {"gross_paise": b.lot_gross(person), "farmer_fee_paise": b.lot_fee(person),
                    "labour_paise": b.labour(person), "transport_paise": 0, "recovery_paise": 0,
                    "net_paise": b.farmer_payable(person)}
            bad = {k: pv.get(k) for k, v in want.items() if str(pv.get(k)) != str(v)}
            return f"preview {bad} want {want}" if bad else None

        return Expect(f"settlement {person}", "settlement", check)

    def reversal_verify(self, label: str, apply: Callable[[], None], undo_apply: Callable[[], None]
                        ) -> Callable[[], list[str]]:
        """If the reversing amendment is not surfaced on the job, still detect whether it took effect, so later steps
        are compared against the real state. The step fails either way."""
        def verify() -> list[str]:
            if label in self.records:
                return self.check_all()
            apply()
            problems = self.check_all()
            if not problems:
                return ["the reversal took effect, but its amendment is not on job.recorded[] / draft_ids / "
                        "draft events"]
            undo_apply()
            return self.check_all()

        return verify

    def http_step(self, step: str, fn: Callable[[], list[str]], expected: str) -> None:
        try:
            problems = fn()
        except StepError as exc:
            problems = [str(exc)]
        self.row(step, not problems, expected, "; ".join(problems) if problems else "as expected", [])

    def party_expect(self, person: str, role: str) -> Expect:
        def check(d: dict[str, Any]) -> str | None:
            p = d["payload"]
            if not is_person(p, person):
                return f"name {names(p)!r}"
            if role not in (p.get("roles") or []):
                return f"roles {p.get('roles')}"
            return None

        def done(out: dict[str, Any]) -> None:
            self.parties[person] = out["receipt"]["result"]["party"]

        return Expect(f"{role} {person}", "party_create", check, done)

    def lot_expect(self, person: str, qty: str) -> Expect:
        def check(d: dict[str, Any]) -> str | None:
            p = d["payload"]
            party = self.parties.get(person)
            if party is None:
                return "farmer not confirmed yet"
            if p.get("farmer_id") != party["id"]:
                return f"farmer_id {p.get('farmer_id')}"
            if not dec_eq(p.get("quantity"), qty) or p.get("unit") != "crate":
                return f"quantity {p.get('quantity')} {p.get('unit')}"
            if not any(a in text_of(p.get("crop")) for a in CROP_ALIASES):
                return f"crop {p.get('crop')!r}"
            if self.transport == "per_lot" and str(p.get("transport_paise")) != "0":
                return f"transport_paise {p.get('transport_paise')!r} (answered {self.transport_answer!r})"
            return None

        def done(out: dict[str, Any]) -> None:
            self.lot_ids[person] = out["receipt"]["result"]["lot"]["id"]
            self.book.arrival(person, qty)

        return Expect(f"lot {person} {qty} crate", "lot_intake", check, done)

    def sale_expect(self, label: str, lot: str, qty: str, rate: str, mode: str, buyer: str = "suresh") -> Expect:
        def check(d: dict[str, Any]) -> str | None:
            p = d["payload"]
            if p.get("lot_id") != self.lot_ids.get(lot):
                return f"lot_id {p.get('lot_id')} (want {lot}'s lot)"
            if buyer not in self.parties or p.get("buyer_id") != self.parties[buyer]["id"]:
                return f"buyer_id {p.get('buyer_id')}"
            if not dec_eq(p.get("quantity"), qty) or not dec_eq(p.get("rate_rupees"), rate):
                return f"{p.get('quantity')} x {p.get('rate_rupees')}"
            if p.get("payment_mode") != mode:
                return f"payment_mode {p.get('payment_mode')}"
            return None

        def done(out: dict[str, Any]) -> None:
            sale = out["receipt"]["result"]["sale"]
            self.sale_ids[label] = sale["id"]
            before = self.book.lot_fee(lot)
            self.book.sales[label] = {"lot": lot, "buyer": buyer, "qty": qty, "rate": rate, "mode": mode}
            if mode == "cash":
                self.book.cash += line_paise(qty, rate)
            gross, delta = line_paise(qty, rate), self.book.lot_fee(lot) - before
            if int(sale["gross_paise"]) != gross or int(sale["farmer_fee_paise"]) != delta:
                self.side_problems.append(
                    f"sale receipt gross/fee {sale['gross_paise']}/{sale['farmer_fee_paise']} != {gross}/{delta}"
                )

        return Expect(f"sale {qty} x {rate} {mode}", "sale", check, done)

    side_problems: list[str]
    query_reply: str | None = None
    final_reply: str = ""
    last_question: str = ""

    def with_side(self, fn: Callable[[], list[str]]) -> Callable[[], list[str]]:
        def run() -> list[str]:
            out = list(self.side_problems)
            self.side_problems.clear()
            return out + fn()

        return run

    def register_step(self, note: str | None = None, name: str = "1 register 3 farmers + lots") -> None:
        # 1. three farmers and their lots from one note
        first_party: dict[str, Any] = {}

        def remember_first(out: dict[str, Any]) -> None:
            if not first_party:
                first_party.update(out)

        exps = [self.party_expect(p, "farmer") for p in ("ramesh", "vighnesh", "ganesh")]
        for e in exps:
            inner = e.on_confirm

            def chained(out: dict[str, Any], inner: Any = inner) -> None:
                inner(out)
                remember_first(out)

            e.on_confirm = chained
        exps += [self.lot_expect("ramesh", "40"), self.lot_expect("vighnesh", "20"), self.lot_expect("ganesh", "50")]

        def verify_register() -> list[str]:
            out = []
            if first_party:
                d = first_party["draft"]
                body = {"revision": d["revision"], "preview_hash": d["preview_hash"]}
                again = self.api.req("POST", f"/api/drafts/{d['id']}/confirm",
                                     json_body={**body, "idempotency_key": f"e2e-again-{uuid.uuid4().hex}"}, expect=())
                if again.status_code == 200 and again.json()["receipt"]["id"] != first_party["receipt"]["id"]:
                    out.append("confirming an auto-recorded draft again produced a second receipt")
                farmers = self.api.get("/api/parties?role=farmer")["items"]
                if len(farmers) != len([p for p in ("ramesh", "vighnesh", "ganesh") if p in self.parties]):
                    out.append(f"farmer count {len(farmers)} after the replay")
            return out + self.check_all()

        def answer_transport(job: dict[str, Any]) -> list[str]:
            """Per-lot transport: expect ONE batched question naming all three farmers, answer it once."""
            if self.transport != "per_lot":
                return []
            out: list[str] = []
            clar = job.get("clarification") or {}
            question = clar.get("question") or job.get("reply") or ""
            if "transport_paise" not in (clar.get("missing_fields") or []):
                out.append(f"no transport question: {question!r}")
            elif question.lower().count("transport") != 1 or not all(
                is_person({"display_name": question}, p) for p in ("ramesh", "vighnesh", "ganesh")
            ):
                out.append(f"transport question not one batched question for all 3 lots: {question!r}")
            answer = self.send("1t transport answer", self.transport_answer)
            if answer["stage"] in ("failed", "rejected") or (answer.get("clarification") or {}).get("question"):
                out.append(f"transport answer not applied: stage={answer['stage']} "
                           f"reply={answer.get('reply') or (answer.get('clarification') or {}).get('question')!r}")
            return out

        self.voice_step(
            name, note or NOTES["register"], exps, verify=self.with_side(verify_register),
            before_confirm=answer_transport,
            expected="3 farmers + 3 lots recorded with zero confirms; lots 40/20/50 crate; labour Rs 550.00 "
                     "accrued; farmer_payable -200/-100/-250",
        )

    def settle_patti_reply(self, job: dict[str, Any], labels: tuple[str, str, str], person: str = "ramesh"
                           ) -> list[str]:
        """Records in order (buyer, sale, settlement), then a finalised patti created after the settlement, and a
        reply stating the farmer's net payable with a direction word and no minus sign."""
        b = self.book
        out: list[str] = []
        recs = [self.records.get(lbl) for lbl in labels]
        if all(r and r.get("receipt") for r in recs):
            times = [r["receipt"]["created_at"] for r in recs]  # type: ignore[index]
            if times != sorted(times):
                out.append(f"record order {list(zip(labels, times, strict=True))}")
        settle_at = (recs[2] or {}).get("receipt", {}).get("created_at") if recs[2] else None
        want = b.farmer_payable(person)
        rupee = f"{want // 100:,}"
        deadline = time.monotonic() + RESUME_WAIT_S
        patti_ok, reply_ok, last_problem, final_text = False, False, "", ""
        while True:
            docs = [d for d in self.api.get("/api/documents")["items"]
                    if d["type"] in ("lot_patti", "farmer_daily_patti")]
            early = [d for d in docs if settle_at and d["created_at"] < settle_at]
            good = [
                d for d in docs
                if settle_at and d["created_at"] >= settle_at and d.get("settlement_status") in (None, "finalised")
                and str((d.get("totals") or {}).get("net_payable_paise",
                                                    (d.get("totals") or {}).get("settled_net_paise"))) == str(want)
            ]
            patti_ok = bool(good) and not early
            job = self.api.get(f"/api/jobs/{job['job_id']}")
            self.event_drafts()
            texts = [t for t in [job.get("reply"), *self.step_texts] if t]
            final_text = texts[-1] if texts else ""
            reply_ok, last_problem = False, "no reply text"
            for t in reversed(texts):
                why = net_reply_problem(t, want)
                if why is None:
                    reply_ok = True
                    break
                last_problem = why
            if patti_ok and reply_ok:
                break
            if time.monotonic() > deadline:
                break
            time.sleep(2)
        if early:
            out.append(f"a patti was issued before the settlement: {[d['serial'] for d in early]}")
        if not patti_ok and not early:
            seen = [(d["type"], d["created_at"], d.get("settlement_status"), d.get("totals")) for d in docs]
            out.append(f"no finalised patti after the settlement with net {rupee}: {seen}")
        if not reply_ok:
            out.append(f"final reply does not state the net payable Rs {rupee} to Ramesh correctly "
                       f"({last_problem}): {final_text!r}")
        self.final_reply = final_text
        return out

    def run_pura_lot(self) -> None:
        """A real user note: whole lot sold to a new buyer, patti wanted, and 'how much do I owe the farmer?'.
        Expected, all recorded with no taps and in this order: buyer Farhan, the sale 40 x 400, the settlement of
        Ramesh's lot, then the patti issued after the settlement. The final reply states the net payable."""
        self.side_problems = []
        b = self.book
        self.signup_and_business()
        self.register_step()

        def sale_check(d: dict[str, Any]) -> str | None:
            p = d["payload"]
            if p.get("lot_id") != self.lot_ids.get("ramesh"):
                return f"lot_id {p.get('lot_id')} (want Ramesh's lot)"
            if "farhan" not in self.parties or p.get("buyer_id") != self.parties["farhan"]["id"]:
                return f"buyer_id {p.get('buyer_id')}"
            if not dec_eq(p.get("quantity"), "40") or not dec_eq(p.get("rate_rupees"), "400"):
                return f"{p.get('quantity')} x {p.get('rate_rupees')}"
            return None

        def sale_done(out: dict[str, Any]) -> None:
            p, sale = out["draft"]["payload"], out["receipt"]["result"]["sale"]
            mode = p.get("payment_mode") or "credit"  # not said in the note; the money checks follow what was used
            b.sales["p1"] = {"lot": "ramesh", "buyer": "farhan", "qty": "40", "rate": "400", "mode": mode}
            if mode == "cash":
                b.cash += line_paise("40", "400")
            if int(sale["gross_paise"]) != 1600000 or int(sale["farmer_fee_paise"]) != b.lot_fee("ramesh"):
                self.side_problems.append(f"sale receipt gross/fee {sale['gross_paise']}/{sale['farmer_fee_paise']}"
                                          f" != 1600000/{b.lot_fee('ramesh')}")

        labels = ("buyer farhan", "sale 40 x 400", "settlement ramesh")

        self.voice_step(
            "P pura lot sold + patti + kitna dena", NOTES["pura_lot"],
            [self.party_expect("farhan", "buyer"), Expect("sale 40 x 400", "sale", sale_check, sale_done),
             self.settle_expect("ramesh")],
            verify=self.with_side(self.check_all), post_check=lambda job: self.settle_patti_reply(job, labels),
            expected="no taps: buyer Farhan, sale 40x400 = Rs 16000, settlement of Ramesh's lot (fee Rs 960, hamali "
                     "Rs 200, net Rs 14840), then the patti; reply states Rs 14,840 payable to Ramesh, no minus sign",
        )

    def record_ids(self, label: str) -> set[str]:
        rec = self.records.get(label) or {}
        d, r = rec.get("draft") or {}, rec.get("receipt") or {}
        ids = {d.get("id"), r.get("id"), r.get("business_event_id")}
        for v in (r.get("result") or {}).values():
            if isinstance(v, dict):
                ids |= {v.get("id"), v.get("payment_id")}
        return {x for x in ids if x}

    def reply_texts(self, job: dict[str, Any]) -> list[str]:
        job = self.api.get(f"/api/jobs/{job['job_id']}")
        self.event_drafts()
        return [t for t in [job.get("reply"), *self.step_texts] if t]

    def reply_check(self, amounts: Callable[[], list[int]], words: tuple[str, ...] = ()
                    ) -> Callable[[dict[str, Any]], list[str]]:
        def check(job: dict[str, Any]) -> list[str]:
            want = amounts()
            texts = self.reply_texts(job)
            last = "no reply"
            for t in reversed(texts):
                why = figures_problem(t, want, words)
                if why is None:
                    return []
                last = why
            return [f"reply ({last}): {(texts or [''])[-1]!r}"]

        return check

    def run_user_guide(self) -> None:
        """TESTING.md, step by step, as Hindi notes. Setup: commission farmer 6%, no labour, no transport."""
        self.side_problems = []
        b = self.book
        self.signup_and_business()
        self.register_step(NOTES["ug_register"], "1 register (TESTING.md 1)")

        def lot_is(person: str) -> Callable[[dict[str, Any]], str | None]:
            def check(d: dict[str, Any]) -> str | None:
                lid = d["payload"].get("lot_id")
                return None if lid and lid == self.lot_ids.get(person) else f"lot_id {lid}"

            return check

        # 1b. arrival correction: Ganesh 50 -> 55 crates, same lot, original kept
        def arrival_fix_check(d: dict[str, Any]) -> str | None:
            p = d["payload"]
            if p.get("action") != "replace" or not dec_eq((p.get("replacement") or {}).get("quantity"), "55"):
                return f"{p.get('action')} {p.get('replacement')}"
            if p.get("target_id") not in self.record_ids("lot ganesh 50 crate"):
                return f"target_id {p.get('target_id')} is not Ganesh's arrival"
            return None

        def arrival_fixed(out: dict[str, Any]) -> None:
            b.lots["ganesh"]["received"] = Decimal(55)

        def verify_arrival_fix() -> list[str]:
            out = self.check_all()
            rec = self.records.get("lot ganesh 50 crate")
            if rec:
                original = self.api.get(f"/api/drafts/{rec['draft']['id']}")
                if original["status"] != "committed" or not original.get("receipt"):
                    out.append(f"original arrival not kept: {original['status']}")
                lots = [lot for lot in self.api.get("/api/lots")["items"]
                        if lot["farmer"]["id"] == (self.parties.get("ganesh") or {}).get("id")]
                if [lot["id"] for lot in lots] != [self.lot_ids.get("ganesh")]:
                    out.append(f"Ganesh's lots after the correction: {[lot['short_ref'] for lot in lots]} "
                               "(want the same single lot)")
            return out

        self.voice_step(
            "1b Ganesh brought 55, not 50", NOTES["ug_1b"],
            [Expect("amendment arrival 55", "amendment", arrival_fix_check, arrival_fixed)],
            verify=self.with_side(verify_arrival_fix),
            expected="amendment recorded: Ganesh's lot now 55 crates; same lot id; original arrival kept",
        )

        # 2. whole lot to Farhan on credit, patti, how much to pay the farmer
        labels = ("buyer farhan", "sale 40 x 400 credit", "settlement ramesh")
        self.voice_step(
            "2 Ramesh lot to Farhan + patti + kitna dena", NOTES["ug_2"],
            [self.party_expect("farhan", "buyer"), self.sale_expect("u1", "ramesh", "40", "400", "credit", "farhan"),
             self.settle_expect("ramesh")],
            verify=self.with_side(self.check_all), post_check=lambda job: self.settle_patti_reply(job, labels),
            expected="Farhan added; sale Rs 16,000; Ramesh's lot settled; patti issued; reply Rs 15,040 to pay Ramesh",
        )
        # 3-4. sale to a new buyer, then the correction 10 -> 8
        self.voice_step(
            "3 Vignesh 10 crates to Suresh Traders", NOTES["ug_3"],
            [self.party_expect("suresh", "buyer"), self.sale_expect("u3", "vighnesh", "10", "500", "credit")],
            verify=self.with_side(self.check_all), expected="Suresh Traders added; sale Rs 5,000",
        )

        def amend_check(d: dict[str, Any]) -> str | None:
            p = d["payload"]
            if p.get("action") != "replace" or not dec_eq((p.get("replacement") or {}).get("quantity"), "8"):
                return f"{p.get('action')} {p.get('replacement')}"
            if p.get("target_id") not in self.record_ids("sale 10 x 500 credit"):
                return f"target_id {p.get('target_id')} is not the Suresh sale"
            return None

        def amend_done(out: dict[str, Any]) -> None:
            b.sales["u3"] = {**b.sales["u3"], "qty": "8"}

        self.voice_step(
            "4 correction 10 -> 8 crates", NOTES["ug_4"],
            [Expect("amendment qty 8", "amendment", amend_check, amend_done)],
            verify=self.with_side(self.check_all), expected="correction recorded; that sale is now Rs 4,000",
        )

        def money(label: str, kind: str, party: str, field_: str, paise: int, mode: str,
                  done: Callable[[], None]) -> Expect:
            def check(d: dict[str, Any]) -> str | None:
                p = d["payload"]
                if party not in self.parties or p.get(field_) != self.parties[party]["id"]:
                    return f"{field_} {p.get(field_)}"
                if str(p.get("amount_paise")) != str(paise) or p.get("mode") != mode:
                    return f"{p.get('amount_paise')} {p.get('mode')}"
                return None

            return Expect(label, kind, check, lambda out: done())

        def collected() -> None:
            b.collections["suresh"] = b.collections.get("suresh", 0) + 300000
            b.cash += 300000

        self.voice_step(
            "5 Suresh Traders paid 3000 cash", NOTES["ug_5"],
            [money("collection Rs 3000 cash", "collection", "suresh", "party_id", 300000, "cash", collected)],
            verify=self.with_side(self.check_all), expected="collection Rs 3,000",
        )

        # 6-7. the rate is missing: a question and nothing recorded; the answer records the sale
        RATE_WORDS = ("rate", "रेट", "भाव", "दाम", "कीमत", "price", "रुपये क्रेट", "per crate")

        def asks_rate(job: dict[str, Any]) -> list[str]:
            q = (job.get("clarification") or {}).get("question") or job.get("reply") or ""
            if job.get("recorded"):
                return [f"recorded before asking: {[r.get('summary') for r in job['recorded']]}"]
            if not any(w in q.lower() for w in RATE_WORDS):
                return [f"question does not ask for the rate: {q!r}"]
            return []

        self.voice_step(
            "6 Ganesh 5 crates to Suresh, no rate", NOTES["ug_6"], [], read_only=asks_rate, keep_open=True,
            verify=self.with_side(self.check_all), expected="a question asking for the rate; nothing recorded",
        )
        q_job = self.sends.get("6 Ganesh 5 crates to Suresh, no rate", ("", "", ""))[2]
        self.voice_step(
            "7 answer: 450 a crate", NOTES["ug_7"], [self.sale_expect("u6", "ganesh", "5", "450", "credit")],
            verify=self.with_side(self.check_all), extra_jobs=(q_job,) if q_job else (),
            expected="sale Rs 2,250 recorded",
        )

        # 8. payout to Ramesh against his settled payable
        def paid_out() -> None:
            b.payouts["ramesh"] = b.payouts.get("ramesh", 0) + 500000
            b.cash -= 500000

        payout = money("payout Rs 5000 cash", "payout", "ramesh", "farmer_id", 500000, "cash", paid_out)
        inner_check = payout.check

        def payout_check(d: dict[str, Any]) -> str | None:
            why = inner_check(d)
            after = (d.get("preview") or {}).get("payable_after_paise")
            want = b.farmer_payable("ramesh") - 500000
            return why or (None if str(after) == str(want) else f"payable_after {after}, want {want}")

        payout.check = payout_check
        self.voice_step(
            "8 paid Ramesh 5000 cash", NOTES["ug_8"], [payout],
            verify=self.with_side(self.check_all), expected="payout Rs 5,000; Ramesh is now owed Rs 10,040",
        )

        # 9-10. advance, then 'that last entry was wrong'
        def advanced() -> None:
            b.advances["ganesh"] = b.advances.get("ganesh", 0) + 50000
            b.cash -= 50000

        self.voice_step(
            "9 advance 500 cash to Ganesh", NOTES["ug_9"],
            [money("advance Rs 500 cash", "advance", "ganesh", "farmer_id", 50000, "cash", advanced)],
            verify=self.with_side(self.check_all), expected="advance Rs 500",
        )

        def undo_check(d: dict[str, Any]) -> str | None:
            p = d["payload"]
            if p.get("action") != "reverse":
                return f"action {p.get('action')}"
            if p.get("target_id") not in self.record_ids("advance Rs 500 cash"):
                return f"target_id {p.get('target_id')} is not the advance"
            return None

        def undone(out: dict[str, Any]) -> None:
            b.advances["ganesh"] -= 50000
            b.cash += 50000

        self.voice_step(
            "10 that last entry was wrong, remove it", NOTES["ug_10"],
            [Expect("undo of the advance", "amendment", undo_check, undone)],
            verify=self.with_side(self.reversal_verify("undo of the advance", lambda: undone({}), advanced)),
            expected="the advance is undone",
        )

        # 11-13. questions
        self.voice_step(
            "11 how much does Suresh Traders owe", NOTES["ug_11"], [], verify=self.with_side(self.check_all),
            read_only=self.reply_check(lambda: [325000], RECEIVE),
            expected="Rs 3,250 to receive (4,000 + 2,250 - 3,000)",
        )
        self.voice_step(
            "12 how much to pay Vignesh", NOTES["ug_12"], [], verify=self.with_side(self.check_all),
            read_only=self.reply_check(lambda: [376000], ESTIMATE),
            expected="Rs 3,760 (4,000 - 240 commission), as an estimate because the lot is not settled",
        )
        self.voice_step(
            "13 today's account", NOTES["ug_13"], [], verify=self.with_side(self.check_all),
            # TESTING.md's figures; the balance checks after every step use the independently computed book.
            read_only=self.reply_check(lambda: [2225000, 133500, 300000, 500000]),
            expected="sales Rs 22,250, commission Rs 1,335, collected Rs 3,000, paid out Rs 5,000",
        )

        # 14-15. carry forward, close the day
        def carried(person: str) -> Callable[[dict[str, Any]], None]:
            def done(out: dict[str, Any]) -> None:
                b.lots[person]["carried"] = True
                q = (out["draft"].get("preview") or {}).get("quantity")
                if not dec_eq(q, str(b.available(person))):
                    self.side_problems.append(f"{person} carried {q}, want {b.available(person)}")

            return done

        self.voice_step(
            "14 carry Vignesh + Ganesh forward", NOTES["ug_14"],
            [Expect("carry Vignesh", "lot_carry", lot_is("vighnesh"), carried("vighnesh")),
             Expect("carry Ganesh", "lot_carry", lot_is("ganesh"), carried("ganesh"))],
            verify=self.with_side(self.check_all), expected="Vignesh 12 crates and Ganesh 50 crates carried forward",
        )
        leftovers = []
        for did in sorted(self.all_drafts):
            d = self.api.get(f"/api/drafts/{did}")
            if d["status"] in ("awaiting_confirmation", "blocked"):
                self.cancel(did)
                leftovers.append(d["kind"])

        def close_check(d: dict[str, Any]) -> str | None:
            return None if d["payload"].get("business_date") == today() else "business_date"

        def verify_close() -> list[str]:
            out = self.check_all()
            if self.api.get(f"/api/business-days/{today()}")["status"] not in ("closed", "closed_with_amendments"):
                out.append("day not closed")
            if leftovers:
                out.append(f"cancelled leftover drafts before close: {leftovers}")
            return out

        self.voice_step("15 close today's day", NOTES["ug_15"], [Expect("day_close", "day_close", close_check)],
                        verify=self.with_side(verify_close), expected="day closed")

    def run(self) -> None:
        self.side_problems = []
        b = self.book
        self.signup_and_business()

        self.register_step()

        # 2. sale to a new buyer: buyer draft first, the sale draft resumes after it is confirmed
        self.voice_step(
            "2 sale to new buyer (credit)", NOTES["sale_new_buyer"],
            [self.party_expect("suresh", "buyer"), self.sale_expect("s1", "ramesh", "20", "500", "credit")],
            verify=self.with_side(self.check_all),
            expected="buyer + sale 20x500 credit recorded; gross Rs 10000, fee Rs 600; Ramesh lot avail 20; "
                     "Suresh due Rs 10000; Ramesh payable Rs 9200",
        )

        # 2b. arrival correction below what is already sold (20 of 40): refused with a question, nothing recorded
        def refused_with_question(job: dict[str, Any]) -> list[str]:
            out = []
            if job.get("recorded"):
                out.append(f"recorded: {[r.get('summary') for r in job['recorded']]}")
            if not asked(job):
                out.append(f"no question (stage {job['stage']}, reply {job.get('reply')!r})")
            return out

        self.voice_step(
            "2b arrival corrected below sold quantity", NOTES["arrival_below_sold"], [],
            read_only=refused_with_question, verify=self.with_side(self.check_all),
            expected="refused with a question (20 crates already sold); nothing recorded; lot still 40 received / 20 "
                     "available",
        )

        # 3. second sale (the correction target), existing buyer
        self.voice_step(
            "3 sale to existing buyer (credit)", NOTES["sale_existing_buyer"],
            [self.sale_expect("s2", "vighnesh", "10", "450", "credit")],
            verify=self.with_side(self.check_all),
            expected="sale 10x450 credit recorded; gross Rs 4500, fee Rs 270; Vighnesh lot avail 10; "
                     "Suresh due Rs 14500",
        )

        # 3b. ambiguous note (no rate): a question and NO receipt; the answer then records it
        def ask_then_answer(job: dict[str, Any]) -> list[str]:
            out = []
            if job.get("recorded"):
                out.append(f"recorded before asking: {[r.get('summary') for r in job['recorded']]}")
            for did in job["draft_ids"]:
                d = self.api.get(f"/api/drafts/{did}")
                if d["status"] == "committed":
                    out.append(f"{d['kind']} committed although the rate was not said")
            question = asked(job, ("rate", "रेट", "भाव", "दाम", "कीमत", "price"))
            if not question:
                out.append(f"no question asked (stage {job['stage']}, reply {job.get('reply')!r})")
            self.last_question = question
            self.send("3b answer", NOTES["ambiguous_answer"])
            return out

        self.voice_step(
            "3b ambiguous sale (no rate) -> question, answer", NOTES["ambiguous_sale"],
            [self.sale_expect("s3", "ganesh", "5", "450", "credit")], before_confirm=ask_then_answer,
            verify=self.with_side(self.check_all),
            expected="question about the rate and no receipt; after '450 रुपये क्रेट' sale 5x450 credit recorded; "
                     "Ganesh lot avail 45; fee Rs 135; Suresh due Rs 16750",
        )

        # 4. collection
        def collection_expect(label: str, paise: int, mode: str) -> Expect:
            def check(d: dict[str, Any]) -> str | None:
                p = d["payload"]
                if "suresh" not in self.parties or p.get("party_id") != self.parties["suresh"]["id"]:
                    return f"party_id {p.get('party_id')}"
                if str(p.get("amount_paise")) != str(paise) or p.get("mode") != mode:
                    return f"{p.get('amount_paise')} {p.get('mode')}"
                return None

            def done(out: dict[str, Any]) -> None:
                b.collections["suresh"] = b.collections.get("suresh", 0) + paise
                if mode == "cash":
                    b.cash += paise

            return Expect(label, "collection", check, done)

        self.voice_step(
            "4 collection cash", NOTES["collection"],
            [collection_expect("collection Rs 5000 cash", 500000, "cash")],
            verify=self.with_side(self.check_all),
            expected="collection 500000 cash recorded; Suresh due Rs 11750; cash +Rs 5000",
        )

        # 4b-4c. duplicate safety: the same note re-sent inside the duplicate window, and the same request replayed
        def duplicate_notice(job: dict[str, Any]) -> list[str]:
            reason = (job.get("clarification") or {}).get("reason")
            if reason == "possible_duplicate":
                return []
            return [f"clarification reason {reason!r}, want possible_duplicate"]

        self.voice_step(
            "4b same note re-sent (duplicate window)", NOTES["collection"], [], read_only=duplicate_notice,
            verify=self.with_side(self.check_all),
            expected="no second record; a duplicate question or notice; balances unchanged",
        )

        def replay_request() -> list[str]:
            crid, text, job_id = self.sends["4 collection cash"]
            before = self.api.get(f"/api/jobs/{job_id}")
            ack = self.api.post("/api/messages/text", {"client_request_id": crid, "text": text})
            out = []
            if ack.get("job_id") != job_id:
                out.append(f"replayed request got job {ack.get('job_id')} != original {job_id}")
            time.sleep(3)
            after = self.api.get(f"/api/jobs/{job_id}")
            ids_before = sorted(r.get("draft_id") for r in before.get("recorded") or [])
            ids_after = sorted(r.get("draft_id") for r in after.get("recorded") or [])
            if ids_before != ids_after:
                out.append(f"recorded[] changed on replay: {ids_before} -> {ids_after}")
            return out + self.check_all()

        self.http_step("4c same request replayed (client_request_id)", replay_request,
                       "202 with the same job id; recorded[] unchanged; balances unchanged")

        # 5. labour (hamali) paid
        def cost_check(d: dict[str, Any]) -> str | None:
            p = d["payload"]
            if p.get("category") != "labour" or str(p.get("amount_paise")) != "20000" or p.get("mode") != "cash":
                return f"{p.get('category')} {p.get('amount_paise')} {p.get('mode')}"
            return None

        def cost_done(out: dict[str, Any]) -> None:
            b.labour_paid += 20000
            b.cash -= 20000

        self.voice_step(
            "5 hamali cost payment", NOTES["cost"],
            [Expect("cost_payment labour Rs 200 cash", "cost_payment", cost_check, cost_done)],
            verify=self.with_side(self.check_all),
            expected="cost_payment labour 20000 cash recorded; labour payable Rs 350; cash Rs 4800",
        )

        # 5b-5c. voice undo of the previous entry: a reversing amendment, original kept
        self.voice_step(
            "5b collection UPI (to be undone by voice)", NOTES["collection_upi"],
            [collection_expect("collection Rs 1000 upi", 100000, "upi")],
            verify=self.with_side(self.check_all), expected="collection 100000 upi recorded; Suresh due Rs 10750",
        )

        def targets(label: str) -> set[str]:
            rec = self.records.get(label) or {}
            d, r = rec.get("draft") or {}, rec.get("receipt") or {}
            res = (r.get("result") or {}).get("collection") or {}
            return {x for x in (d.get("id"), r.get("id"), r.get("business_event_id"), res.get("payment_id")) if x}

        def undo_check(d: dict[str, Any]) -> str | None:
            p = d["payload"]
            if p.get("action") != "reverse":
                return f"action {p.get('action')}"
            if p.get("target_id") not in targets("collection Rs 1000 upi"):
                return f"target_id {p.get('target_id')} is not the UPI collection"
            return None

        def undo_done(out: dict[str, Any]) -> None:
            b.collections["suresh"] -= 100000

        self.voice_step(
            "5c voice undo of the previous entry", NOTES["voice_undo"],
            [Expect("amendment reverse UPI collection", "amendment", undo_check, undo_done)],
            verify=self.with_side(self.reversal_verify(
                "amendment reverse UPI collection", lambda: undo_done({}),
                lambda: b.collections.__setitem__("suresh", b.collections["suresh"] + 100000))),
            expected="amendment (reverse) of the UPI collection recorded; Suresh due back to Rs 11750",
        )

        # 5d-5e. HTTP undo of a recorded entry (b-views Undo action), then a repeated undo with no second effect
        self.voice_step(
            "5d collection bank (to be undone over HTTP)", NOTES["collection_bank"],
            [collection_expect("collection Rs 2000 bank", 200000, "bank")],
            verify=self.with_side(self.check_all), expected="collection 200000 bank recorded; Suresh due Rs 9750",
        )

        def undo_over_http() -> list[str]:
            rec = self.records.get("collection Rs 2000 bank")
            if not rec:
                return ["nothing to undo (5d did not record)"]
            did = rec["draft"]["id"]
            key = f"e2e-undo-{uuid.uuid4().hex}"
            first = self.http_undo(did, key)
            out = []
            if first.status_code not in (200, 201):
                return [f"undo -> {first.status_code}: {first.text[:300]}"]
            b.collections["suresh"] -= 200000
            out += self.check_all()
            replay = self.http_undo(did, key)
            same_receipt = (
                replay.status_code in (200, 201)
                and (replay.json().get("receipt") or {}).get("id") == (first.json().get("receipt") or {}).get("id")
                and replay.json().get("replayed") is True
            )
            if not same_receipt:
                out.append(f"undo replayed with the same Idempotency-Key -> {replay.status_code}, "
                           f"same receipt and replayed flag: {same_receipt}")
            second = self.http_undo(did)
            if second.status_code not in (200, 201, 409):
                out.append(f"undo again with a new key -> {second.status_code}: {second.text[:200]}")
            out += [f"after repeated undo: {x}" for x in self.check_all()]
            original = self.api.get(f"/api/drafts/{did}")
            if original["status"] != "committed" or not original.get("receipt"):
                out.append(f"original record not preserved: status {original['status']}")
            return out

        self.http_step("5e HTTP undo of the bank collection", undo_over_http,
                       "2xx; Suresh due back to Rs 11750; repeated undo has no second effect; original kept")

        # 6. correction of the confirmed Vighnesh sale: 10 -> 8 crates (amendment, original preserved)
        def amend_check(d: dict[str, Any]) -> str | None:
            p = d["payload"]
            sid = self.sale_ids.get("s2")
            if sid is None:
                return "target sale not recorded"
            if p.get("action") != "replace":
                return f"action {p.get('action')}"
            repl = p.get("replacement") or {}
            if not dec_eq(repl.get("quantity"), "8"):
                return f"replacement {repl}"
            return None

        def amend_done(out: dict[str, Any]) -> None:
            b.sales["s2"] = {**b.sales["s2"], "qty": "8"}

        def verify_amend() -> list[str]:
            out = self.check_all()
            if "s2" in self.sale_ids:
                orig = self.api.req("GET", f"/api/sales/{self.sale_ids['s2']}", expect=(200, 404))
                if orig.status_code != 200:
                    out.append("original sale no longer readable (originals must be preserved)")
            return out

        self.voice_step(
            "6 correction: sale qty 10 -> 8", NOTES["correction"],
            [Expect("amendment replace qty 8", "amendment", amend_check, amend_done)],
            verify=self.with_side(verify_amend),
            expected="amendment replace quantity 8 recorded; gross Rs 3600, fee Rs 216 (cumulative); Vighnesh lot "
                     "avail 12; Suresh due Rs 10850; commission Rs 951",
        )

        # 7a-7c. settlements and pattis. A patti asked for on an UNSETTLED lot creates a settlement draft and the
        # patti is issued only after that confirmation; on a SETTLED lot it only renders (never posts).

        def patti_issued_after_confirm(job: dict[str, Any]) -> list[str]:
            deadline = time.monotonic() + RESUME_WAIT_S
            while True:
                docs = job.get("documents") or []
                if docs:
                    return []
                if time.monotonic() > deadline:
                    return [f"no patti document on the job {RESUME_WAIT_S}s after the settlement was confirmed"]
                time.sleep(2)
                job = self.api.get(f"/api/jobs/{job['job_id']}")

        def patti_job(job: dict[str, Any]) -> list[str]:
            if job.get("documents"):
                return []
            # D42: on an already settled lot the assistant may point to the existing patti instead of a new revision.
            serials = {d["serial"] for d in self.api.get("/api/documents")["items"]
                       if d["type"] in ("lot_patti", "farmer_daily_patti")}
            reply = job.get("reply") or ""
            if any(sr in reply for sr in serials):
                return []
            return [f"no document on the job and the reply names no existing patti {sorted(serials)}: {reply!r}"]

        self.voice_step(
            "7a patti on unsettled Ramesh lot", NOTES["patti_unsettled"], [self.settle_expect("ramesh")],
            verify=self.with_side(self.check_all), post_check=patti_issued_after_confirm,
            expected="settlement recorded (gross Rs 10000, fee Rs 600, labour Rs 200, net Rs 9200), then the patti "
                     "document; payable unchanged",
        )
        self.voice_step(
            "7b settle Vighnesh lot", NOTES["settlement"], [self.settle_expect("vighnesh")],
            verify=self.with_side(self.check_all),
            expected="settlement: gross Rs 3600, fee Rs 216, labour Rs 100, net Rs 3284; payable unchanged",
        )
        self.voice_step(
            "7c patti on settled Ramesh lot", NOTES["patti"], [], verify=self.with_side(self.check_all),
            expected="statement document only, no draft, balances unchanged", read_only=patti_job,
        )

        # 7d. payout of the net
        def payout_check(d: dict[str, Any]) -> str | None:
            p = d["payload"]
            if p.get("farmer_id") != (self.parties.get("ramesh") or {}).get("id"):
                return f"farmer_id {p.get('farmer_id')}"
            if str(p.get("amount_paise")) != "920000" or p.get("mode") != "cash":
                return f"{p.get('amount_paise')} {p.get('mode')}"
            return None

        def payout_done(out: dict[str, Any]) -> None:
            b.payouts["ramesh"] = b.payouts.get("ramesh", 0) + 920000
            b.cash -= 920000

        self.voice_step(
            "7d payout Ramesh cash", NOTES["payout"],
            [Expect("payout Rs 9200 cash", "payout", payout_check, payout_done)],
            verify=self.with_side(self.check_all),
            expected="payout 920000 cash; Ramesh payable 0; cash -Rs 4400 (no opening cash recorded)",
        )

        # 8. lot dispositions: return Ramesh's rest, close his lot, carry the other two
        def lot_is(person: str) -> Callable[[dict[str, Any]], str | None]:
            def check(d: dict[str, Any]) -> str | None:
                lid = d["payload"].get("lot_id")
                return None if lid and lid == self.lot_ids.get(person) else f"lot_id {lid}"

            return check

        def return_check(d: dict[str, Any]) -> str | None:
            return lot_is("ramesh")(d) or (None if dec_eq(d["payload"].get("quantity"), "20")
                                           else f"quantity {d['payload'].get('quantity')}")

        def return_done(out: dict[str, Any]) -> None:
            b.lots["ramesh"]["returned"] += Decimal(20)

        self.voice_step(
            "8a return Ramesh's 20 crates", NOTES["return"],
            [Expect("lot_return 20", "lot_return", return_check, return_done)],
            verify=self.with_side(self.check_all), expected="lot_return 20; Ramesh lot avail 0; no money change",
        )

        def close_done(out: dict[str, Any]) -> None:
            b.lots["ramesh"]["status"] = "closed"

        self.voice_step(
            "8b close Ramesh's lot", NOTES["close"],
            [Expect("lot_close Ramesh", "lot_close", lot_is("ramesh"), close_done)],
            verify=self.with_side(self.check_all), expected="lot_close; Ramesh lot status closed",
        )

        def carry_done(person: str) -> Callable[[dict[str, Any]], None]:
            def done(out: dict[str, Any]) -> None:
                b.lots[person]["carried"] = True

            return done

        def verify_carry() -> list[str]:
            out = self.check_all()
            day = self.api.get(f"/api/business-days/{today()}")
            if day["status"] != "open":
                out.append(f"day status {day['status']} before close")
            return out

        self.voice_step(
            "8c carry Vighnesh + Ganesh", NOTES["carry"],
            [Expect("lot_carry Vighnesh", "lot_carry", lot_is("vighnesh"), carry_done("vighnesh")),
             Expect("lot_carry Ganesh", "lot_carry", lot_is("ganesh"), carry_done("ganesh"))],
            verify=self.with_side(verify_carry),
            expected="2 lot_carry recorded; stock unchanged (12, 45); no money change",
        )

        # 8d-8e. two duplicate buyers, then a voice merge (owner). Nothing economic moves; the source points to
        # the kept party afterwards and drops out of the default party list.
        def buyer_dup_expect(key: str) -> Expect:
            e = self.party_expect(key, "buyer")
            inner = e.check

            def check(d: dict[str, Any]) -> str | None:
                why = inner(d)
                if why is None and "mohan" not in names(d["payload"]) and "मोहन" not in names(d["payload"]):
                    why = f"name {names(d['payload'])!r}"
                if why is None and key == "mohan_fruits" and is_person(d["payload"], "mohan_co"):
                    why = "this is the company"
                return why

            e.check = check
            return e

        self.voice_step(
            "8d two duplicate buyers", NOTES["two_buyers"],
            [buyer_dup_expect("mohan_co"), buyer_dup_expect("mohan_fruits")],
            verify=self.with_side(self.check_all), expected="2 party_create(buyer); no money change",
        )
        merged: dict[str, str] = {}

        def merge_check(d: dict[str, Any]) -> str | None:
            p = d["payload"]
            ids = {(self.parties.get(k) or {}).get("id") for k in ("mohan_co", "mohan_fruits")}
            pair = {p.get("source_party_id"), p.get("target_party_id")}
            if None in ids or pair != ids:
                return f"source/target {pair} want {ids}"
            return None

        def merge_done(out: dict[str, Any]) -> None:
            merged.update(out["draft"]["payload"])

        def verify_merge() -> list[str]:
            out = self.check_all()
            if not merged:
                return out
            src, tgt = merged["source_party_id"], merged["target_party_id"]
            canon = self.api.get(f"/api/parties/{src}/canonical")
            if canon["canonical_party_id"] != tgt:
                out.append(f"canonical of merged source {canon['canonical_party_id']} != kept {tgt}")
            listed = {p["id"] for p in self.api.get("/api/parties?role=buyer")["items"]}
            if src in listed or tgt not in listed:
                out.append(f"buyer list after merge: source listed={src in listed}, kept listed={tgt in listed}")
            return out

        def merge_followup(job: dict[str, Any]) -> list[str]:
            """If the assistant asks which party to keep, the question must say so; then answer it once."""
            if job["draft_ids"] or job.get("drafts"):
                return []
            q = job.get("reply") or (job.get("clarification") or {}).get("question") or ""
            out = []
            specific = (is_person({"display_name": q}, "mohan_co") and is_person({"display_name": q}, "mohan_fruits")) \
                or any(w in q.lower() for w in ("keep", "रख"))
            if not specific:
                out.append(f"merge clarification does not say what is needed: {q!r}")
            ans = self.send("8e merge follow-up", NOTES["merge_keep"])
            if ans["stage"] in ("failed", "rejected"):
                out.append(f"follow-up {ans['stage']}: {ans.get('error')}")
            return out

        self.voice_step(
            "8e merge duplicate buyers", NOTES["merge"],
            [Expect("party_merge Mohan", "party_merge", merge_check, merge_done, confirm=True)],
            verify=self.with_side(verify_merge), before_confirm=merge_followup,
            expected="party_merge draft waits for one explicit owner confirm; source canonical -> kept; source hidden",
        )

        # 9. read-only query
        def verify_query() -> list[str]:
            return self.check_all()

        def query_reply(job: dict[str, Any]) -> list[str]:
            reply = job.get("reply") or ""
            self.query_reply = reply
            if not any(ch.isdigit() for ch in reply):
                return [f"reply has no figures: {reply!r}"]
            gross = sum(line_paise(x["qty"], x["rate"]) for x in b.sales.values())
            rupee = gross // 100
            shown = (f"{rupee:,}", str(rupee))
            if not any(t in reply.replace("\u20b9", "") for t in shown):
                return [f"reply does not state today's live sales total Rs {rupee:,} "
                        f"({len(b.sales)} sales; amended originals excluded): {reply!r}"]
            return []

        self.voice_step("9 query today's hisab", NOTES["query"], [], verify=self.with_side(verify_query),
                        expected="reply with figures, no draft created, balances unchanged", read_only=query_reply)

        # 10. day close
        leftovers = []
        for did in sorted(self.all_drafts):
            d = self.api.get(f"/api/drafts/{did}")
            if d["status"] in ("awaiting_confirmation", "blocked"):
                self.cancel(did)
                leftovers.append(d["kind"])

        def close_check(d: dict[str, Any]) -> str | None:
            pv = d.get("preview") or {}
            if d["payload"].get("business_date") != today():
                return f"business_date {d['payload'].get('business_date')}"
            if pv.get("missing_fields"):
                return f"blockers {pv.get('warnings')}"
            return None

        def verify_close() -> list[str]:
            out = self.check_all()
            day = self.api.get(f"/api/business-days/{today()}")
            if day["status"] not in ("closed", "closed_with_amendments"):
                out.append(f"day status {day['status']}")
            if leftovers:
                out.append(f"cancelled leftover drafts before close: {leftovers}")
            return out

        self.voice_step("10 day close", NOTES["day_close"], [Expect("day_close today", "day_close", close_check)],
                        verify=self.with_side(verify_close), expected="day_close recorded; day status closed")


def print_table(rows: list[Row], transcripts: list[tuple[str, str]]) -> None:
    print("\n=== voice day E2E ===")
    for r in rows:
        print(f"\n[{'PASS' if r.ok else 'FAIL'}] {r.step}")
        print(f"  expected: {r.expected}")
        print(f"  actual:   {r.actual}")
        print(f"  records:  {', '.join(r.kinds) if r.kinds else '-'}")
    for step, text in transcripts:
        print(f"\n[transcript] {step}: {text}")
    passed = sum(r.ok for r in rows)
    print(f"\n{passed}/{len(rows)} steps passed")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default=os.environ.get("BASE_URL", "http://localhost:18090"))
    ap.add_argument("--audio", action="store_true", help="send step 1 as real Hindi speech (macOS say + ffmpeg)")
    ap.add_argument("--audio-all", action="store_true", help="send every note as speech")
    ap.add_argument("--transport", choices=("none", "per_lot"), default="none",
                    help="per_lot: business uses per_lot_confirmed transport; step 1 answers the batched question "
                         "with --transport-answer")
    ap.add_argument("--transport-answer", default=NOTES["transport_answer"],
                    help="reply to the batched transport question (default: %(default)s)")
    ap.add_argument("--scenario", choices=("all", "day", "pura-lot", "user-guide"), default="all",
                    help="day: the full mandi day; pura-lot: the whole-lot + patti + 'kitna dena' note; all: both, "
                         "each in its own fresh business (default); user-guide: TESTING.md step by step "
                         "(no labour, no transport)")
    ap.add_argument("--json", help="write the results as JSON to this path")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    rows: list[Row] = []
    transcripts: list[tuple[str, str]] = []
    extra: dict[str, Any] = {}
    scenarios = ("day", "pura-lot") if args.scenario == "all" else (args.scenario,)
    with tempfile.TemporaryDirectory(prefix="voice-day-") as workdir:
        mode = "all" if args.audio_all else ("register" if args.audio else "none")
        for scenario in scenarios:
            day = Day(Api(args.base, args.verbose), mode, workdir,
                      "none" if scenario == "user-guide" else args.transport, labour=scenario != "user-guide")
            day.transport_answer = args.transport_answer
            try:
                {"pura-lot": day.run_pura_lot, "user-guide": day.run_user_guide}.get(scenario, day.run)()
            except StepError as exc:
                day.row("setup", False, "stack reachable, signup/login/business ok", str(exc), [])
            except httpx.HTTPError as exc:
                day.row("transport", False, "stack reachable", f"{type(exc).__name__}: {exc}", [])
            for r in day.rows:
                r.step = f"[{scenario}] {r.step}"
            rows += day.rows
            transcripts += [(f"[{scenario}] {st}", t) for st, t in day.transcripts]
            extra[scenario] = {"query_reply": day.query_reply, "final_reply": day.final_reply}
    print_table(rows, transcripts)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump({"base": args.base, "rows": [r.__dict__ for r in rows], "transcripts": transcripts, **extra},
                      fh, ensure_ascii=False, indent=2)
    return 0 if rows and all(r.ok for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
