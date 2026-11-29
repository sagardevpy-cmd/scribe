#!/usr/bin/env python3
"""Black-box voice-first mandi business day against a running TradeScribe stack (D40).

Every business record starts as an assistant note (typed fallback or real audio), is confirmed explicitly through
the draft confirm contract (revision + preview_hash + idempotency key), and is then checked through the read APIs
against amounts computed independently here (integer paise, ROUND_HALF_UP line amounts, cumulative whole-rupee
farmer commission posted as deltas).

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
    "collection": "सुरेश ट्रेडर्स से 5000 रुपये नकद मिले",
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

    def arrival(self, farmer: str, qty: str) -> None:
        self.lots[farmer] = {"received": Decimal(qty), "returned": Decimal(0), "status": "open", "carried": False}

    def labour(self, farmer: str) -> int:
        return line_paise(str(self.lots[farmer]["received"]), str(LABOUR_RATE_RUPEES))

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
    """One draft the step expects. `check` returns a problem string or None; `confirm` False means leave it."""

    label: str
    kind: str
    check: Callable[[dict[str, Any]], str | None]
    on_confirm: Callable[[dict[str, Any]], None] | None = None


@dataclass
class Row:
    step: str
    ok: bool
    expected: str
    actual: str
    kinds: list[str]


class Day:
    def __init__(self, api: Api, audio: str, workdir: str, transport: str = "none"):
        self.api = api
        self.transport = transport  # none | per_lot
        self.transport_answer = NOTES["transport_answer"]
        self.book = Book()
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
            "charges": {**CHARGES, "transport": {
                "basis": "per_lot_confirmed" if self.transport == "per_lot" else "none", "payer": "farmer"}},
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
                if ev["kind"] == "draft" and (ev.get("body") or {}).get("draft_id"):
                    out.append(ev["body"]["draft_id"])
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

    # -------------------------------------------------------------- generic voice step

    def voice_step(self, step: str, text: str, expects: list[Expect], *, verify: Callable[[], list[str]],
                   expected: str, wait_more: float = RESUME_WAIT_S,
                   read_only: Callable[[dict[str, Any]], list[str]] | None = None,
                   before_confirm: Callable[[dict[str, Any]], list[str]] | None = None,
                   post_check: Callable[[dict[str, Any]], list[str]] | None = None) -> None:
        kinds: list[str] = []
        problems: list[str] = []
        try:
            job = self.send(step, text)
            if job["stage"] in ("failed", "rejected"):
                problems.append(f"job {job['stage']}: {job.get('error')}")
            if before_confirm is not None:
                problems.extend(before_confirm(job))
            remaining = list(expects)
            handled: set[str] = set()
            # Drafts normally arrive with the terminal job; only confirmations can trigger resumed drafts.
            idle_until = time.monotonic() + INITIAL_WAIT_S
            while remaining or time.monotonic() < idle_until:
                job = self.api.get(f"/api/jobs/{job['job_id']}")
                listed = [d["id"] for d in job.get("drafts") or []]
                ids = list(dict.fromkeys(job["draft_ids"] + listed + self.event_drafts()))
                fresh = [i for i in ids if i not in handled]
                drafts = []
                for did in fresh:
                    handled.add(did)
                    self.all_drafts.add(did)
                    drafts.append(self.api.get(f"/api/drafts/{did}"))
                drafts.sort(key=lambda d: d["kind"] != "party_create")
                for d in drafts:
                    kinds.append(d["kind"])
                    self.handle(d, remaining, problems)
                if fresh:
                    idle_until = time.monotonic() + wait_more
                if not remaining:
                    break
                if time.monotonic() > idle_until:
                    break
                time.sleep(1.5)
            for e in remaining:
                problems.append(f"missing draft: {e.label}")
            if remaining and job.get("parked"):
                problems.append(f"still parked: {[p.get('summary') for p in job['parked']]}")
            if not expects and handled:
                problems.append(f"read-only step created drafts: {sorted(kinds)}")
            reply = job.get("reply") or (job.get("clarification") or {}).get("question")
            if expects and handled and not job.get("reply"):
                problems.append("job has drafts but no server reply text")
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

    def handle(self, d: dict[str, Any], remaining: list[Expect], problems: list[str]) -> None:
        candidates = [e for e in remaining if e.kind == d["kind"]]
        reasons = []
        chosen = None
        for e in candidates:
            why = e.check(d)
            if why is None:
                chosen = e
                break
            reasons.append(f"{e.label}: {why}")
        if chosen is None:
            detail = "; ".join(reasons) if reasons else "kind not expected in this step"
            summary = (d.get("preview") or {}).get("summary")
            problems.append(f"unexpected {d['kind']} draft ({summary!r}): {detail}; cancelled")
            if d["status"] in ("awaiting_confirmation", "blocked"):
                self.cancel(d["id"])
            return
        if d["status"] != "awaiting_confirmation" or not d.get("can_confirm"):
            missing = (d.get("preview") or {}).get("missing_fields")
            problems.append(f"{chosen.label}: draft {d['status']}, can_confirm={d.get('can_confirm')}, "
                            f"missing={missing}; cancelled")
            remaining.remove(chosen)
            if d["status"] in ("awaiting_confirmation", "blocked"):
                self.cancel(d["id"])
            return
        try:
            out = self.confirm(d)
        except StepError as exc:
            problems.append(f"{chosen.label}: confirm failed: {exc}")
            remaining.remove(chosen)
            return
        remaining.remove(chosen)
        if out["receipt"]["kind"] != d["kind"] or out["draft"]["status"] != "committed":
            problems.append(f"{chosen.label}: receipt/draft not committed: {out['draft']['status']}")
        if chosen.on_confirm:
            chosen.on_confirm(out)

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
                got = int(self.balances(person)["farmer_payable_paise"])
                if got != b.farmer_payable(person):
                    out.append(f"{person} farmer_payable {rupees(got)} != {rupees(b.farmer_payable(person))}")
        if "suresh" in self.parties:
            bal = self.balances("suresh")
            for key, want in (("buyer_receivable_paise", b.buyer_receivable("suresh")),
                              ("party_credit_paise", b.party_credit("suresh"))):
                if int(bal[key]) != want:
                    out.append(f"suresh {key[:-6]} {rupees(int(bal[key]))} != {rupees(want)}")
        s = self.api.get("/api/reports/day-summary")
        pairs = [
            ("commission_accrued", int(s["commission_accrued_paise"]), b.commission()),
            ("sales_gross", int(s["sales"]["full_settlement"]["gross_paise"]),
             sum(line_paise(x["qty"], x["rate"]) for x in b.sales.values())),
            ("labour_payable", int(s["closing"]["labour_payable_paise"]), b.labour_payable()),
            ("buyer_dues", int(s["closing"]["buyer_dues_paise"]), b.buyer_receivable("suresh")),
            ("party_credit", int(s["closing"]["party_credit_paise"]), b.party_credit("suresh")),
            ("farmer_payable_total", int(s["closing"]["farmer_payable_paise"]),
             sum(b.farmer_payable(f) for f in b.lots)),
        ]
        cash = self.api.get("/api/reports/cash-position")["accounts"]["cash"]
        pairs.append(("cash_position", int(cash["position_paise"]), b.cash))
        for name, got, want in pairs:
            if got != want:
                out.append(f"{name} {rupees(got)} != {rupees(want)}")
        return out

    def check_all(self) -> list[str]:
        return self.check_lots() + self.check_money()

    # -------------------------------------------------------------- the day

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

    def sale_expect(self, label: str, lot: str, qty: str, rate: str, mode: str) -> Expect:
        def check(d: dict[str, Any]) -> str | None:
            p = d["payload"]
            if p.get("lot_id") != self.lot_ids.get(lot):
                return f"lot_id {p.get('lot_id')} (want {lot}'s lot)"
            if "suresh" not in self.parties or p.get("buyer_id") != self.parties["suresh"]["id"]:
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
            self.book.sales[label] = {"lot": lot, "buyer": "suresh", "qty": qty, "rate": rate, "mode": mode}
            gross, delta = line_paise(qty, rate), self.book.lot_fee(lot) - before
            if int(sale["gross_paise"]) != gross or int(sale["farmer_fee_paise"]) != delta:
                self.side_problems.append(
                    f"sale receipt gross/fee {sale['gross_paise']}/{sale['farmer_fee_paise']} != {gross}/{delta}"
                )

        return Expect(f"sale {qty} x {rate} {mode}", "sale", check, done)

    side_problems: list[str]
    query_reply: str | None = None

    def with_side(self, fn: Callable[[], list[str]]) -> Callable[[], list[str]]:
        def run() -> list[str]:
            out = list(self.side_problems)
            self.side_problems.clear()
            return out + fn()

        return run

    def run(self) -> None:
        self.side_problems = []
        b = self.book
        self.signup_and_business()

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
                same = self.api.post(f"/api/drafts/{d['id']}/confirm",
                                     {**body, "idempotency_key": first_party["idempotency_key"]})
                if same["receipt"]["id"] != first_party["receipt"]["id"]:
                    out.append("replayed confirmation (same key) returned a different receipt")
                other = self.api.req("POST", f"/api/drafts/{d['id']}/confirm",
                                     json_body={**body, "idempotency_key": f"e2e-other-{uuid.uuid4().hex}"}, expect=())
                if other.status_code == 200 and other.json()["receipt"]["id"] != first_party["receipt"]["id"]:
                    out.append("second confirmation (new key) produced a second receipt")
                farmers = self.api.get("/api/parties?role=farmer")["items"]
                if len(farmers) != len([p for p in ("ramesh", "vighnesh", "ganesh") if p in self.parties]):
                    out.append(f"farmer count {len(farmers)} after replays")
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
            "1 register 3 farmers + lots", NOTES["register"], exps, verify=self.with_side(verify_register),
            before_confirm=answer_transport,
            expected="3 party_create(farmer) + 3 lot_intake; lots 40/20/50 crate; labour Rs 550.00 accrued; "
                     "farmer_payable -200/-100/-250",
        )

        # 2. sale to a new buyer: buyer draft first, the sale draft resumes after it is confirmed
        self.voice_step(
            "2 sale to new buyer (credit)", NOTES["sale_new_buyer"],
            [self.party_expect("suresh", "buyer"), self.sale_expect("s1", "ramesh", "20", "500", "credit")],
            verify=self.with_side(self.check_all),
            expected="party_create(buyer) + sale 20x500 credit; gross Rs 10000, fee Rs 600; Ramesh lot avail 20; "
                     "Suresh due Rs 10000; Ramesh payable Rs 9200",
        )

        # 3. second sale (the correction target), existing buyer
        self.voice_step(
            "3 sale to existing buyer (credit)", NOTES["sale_existing_buyer"],
            [self.sale_expect("s2", "vighnesh", "10", "450", "credit")],
            verify=self.with_side(self.check_all),
            expected="sale 10x450 credit; gross Rs 4500, fee Rs 270; Vighnesh lot avail 10; Suresh due Rs 14500",
        )

        # 4. collection
        def collection_check(d: dict[str, Any]) -> str | None:
            p = d["payload"]
            if "suresh" not in self.parties or p.get("party_id") != self.parties["suresh"]["id"]:
                return f"party_id {p.get('party_id')}"
            if str(p.get("amount_paise")) != "500000" or p.get("mode") != "cash":
                return f"{p.get('amount_paise')} {p.get('mode')}"
            return None

        def collection_done(out: dict[str, Any]) -> None:
            b.collections["suresh"] = b.collections.get("suresh", 0) + 500000
            b.cash += 500000

        self.voice_step(
            "4 collection cash", NOTES["collection"],
            [Expect("collection Rs 5000 cash", "collection", collection_check, collection_done)],
            verify=self.with_side(self.check_all),
            expected="collection 500000 cash; Suresh due Rs 9500; cash +Rs 5000",
        )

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
            expected="cost_payment labour 20000 cash; labour payable Rs 350; cash Rs 4800",
        )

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
            expected="amendment replace quantity 8; gross Rs 3600, fee Rs 216 (cumulative); Vighnesh lot avail 12; "
                     "Suresh due Rs 8600; commission Rs 816",
        )

        # 7a-7c. settlements and pattis. A patti asked for on an UNSETTLED lot creates a settlement draft and the
        # patti is issued only after that confirmation; on a SETTLED lot it only renders (never posts).
        def settle_expect(person: str) -> Expect:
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
            docs = job.get("documents") or []
            return [] if docs else [f"no document on the job (stage {job['stage']})"]

        self.voice_step(
            "7a patti on unsettled Ramesh lot", NOTES["patti_unsettled"], [settle_expect("ramesh")],
            verify=self.with_side(self.check_all), post_check=patti_issued_after_confirm,
            expected="settlement draft (gross Rs 10000, fee Rs 600, labour Rs 200, net Rs 9200), then the patti "
                     "document after confirm; payable unchanged",
        )
        self.voice_step(
            "7b settle Vighnesh lot", NOTES["settlement"], [settle_expect("vighnesh")],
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
            verify=self.with_side(verify_carry), expected="2 lot_carry; stock unchanged (12, 50); no money change",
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
            [Expect("party_merge Mohan", "party_merge", merge_check, merge_done)],
            verify=self.with_side(verify_merge), before_confirm=merge_followup,
            expected="party_merge draft confirmed; source canonical -> kept; source hidden from buyer list",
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
                        verify=self.with_side(verify_close), expected="day_close draft confirmed; day status closed")


def print_table(rows: list[Row], transcripts: list[tuple[str, str]]) -> None:
    print("\n=== voice day E2E ===")
    for r in rows:
        print(f"\n[{'PASS' if r.ok else 'FAIL'}] {r.step}")
        print(f"  expected: {r.expected}")
        print(f"  actual:   {r.actual}")
        print(f"  drafts:   {', '.join(r.kinds) if r.kinds else '-'}")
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
    ap.add_argument("--json", help="write the results as JSON to this path")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    api = Api(args.base, args.verbose)
    with tempfile.TemporaryDirectory(prefix="voice-day-") as workdir:
        mode = "all" if args.audio_all else ("register" if args.audio else "none")
        day = Day(api, mode, workdir, args.transport)
        day.transport_answer = args.transport_answer
        try:
            day.run()
        except StepError as exc:
            day.row("setup", False, "stack reachable, signup/login/business ok", str(exc), [])
        except httpx.HTTPError as exc:
            day.row("transport", False, "stack reachable", f"{type(exc).__name__}: {exc}", [])
    print_table(day.rows, day.transcripts)
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump({"base": args.base, "rows": [r.__dict__ for r in day.rows],
                       "transcripts": day.transcripts, "query_reply": day.query_reply}, fh, ensure_ascii=False,
                      indent=2)
    return 0 if day.rows and all(r.ok for r in day.rows) else 1


if __name__ == "__main__":
    sys.exit(main())
