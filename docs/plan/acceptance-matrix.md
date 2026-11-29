# Acceptance matrix and evidence rules

Initial status for every case is NOT RUN. The primary maintains test/evidence links as implementation proceeds. source-acceptance.csv enumerates all 99 explicit source case IDs plus the golden fixture (local alias F-01), with expected behavior, source page, assigned slice and a planned check ID. These are planned checks, not executed tests.

| Group | Required behavior | Main slice | Verification |
|---|---|---|---|
| BOOT | Public repo, fixed port, root Docker/Compose, .env.example, no-key screen, isolated labelled samples | 1,5 | Fresh checkout + image build + browser |
| AUTH | Real independent SMS OTP; expiry/reuse/attempt limits; revocable secure sessions; no real-record demo bypass | 1,5 | Adapter/integration + real phone |
| SCOPE | App + RLS + composite FK business isolation; actual non-bypass role; pool reuse and job scope | 1–5 | Real PostgreSQL adversarial tests |
| STAFF | Intended invite identity, presets, revocation at confirmation, owner-only close/settings | 1,4 | API + browser + channel |
| PARTY | Original names/aliases, same-name disambiguation, shared phones, optional phone, confirmed create and reviewed merge | 1,4 | Scoped fixtures and browser |
| LOT | Confirmed arrivals, separate deliveries, explicit units/charges, stock movements, no duplicate advance | 1–3 | Domain + API + journal/quantity assertions |
| VOICE | Actual microphone, bounded audio, preserved original, Sarvam result and Gemini/ADK proposal linked to receipt | 2,5 | Real capture/provider trace |
| AGENT | Typed tools, strict proposals, no authority/SQL/commit tool, scoped persistent sessions, replay-safe tools | 2,5 | Security + real ADK restart |
| DRAFT | Missing fields, clarification, party continuation, explicit target, patches, cancellation, multiple drafts | 2 | Domain + browser |
| CONFIRM | Current revision/hash, 30-minute expiry, economic/stock/day/authority recheck, one receipt on replay | 2–5 | PostgreSQL concurrency/failure tests |
| MONEY | Golden F-01; F-02…F-10; separate fee payers, cash/credit, allocations, advances, payouts and non-sale returns | 2,3,4 | Independently expected outputs/reconciliation |
| JOURNAL | Required balanced nonempty posted journals; immutable events and reproducible aggregates | 1–5 | Commit-time DB constraint and reconciliation |
| DOC | Lot/daily pattis, same snapshots/postings, native scripts, versions, print/download and private access | 3–5 | Content/visual + auth tests |
| DAY | Partial return/carry, explicit lot closure, pending work, owner close, no automatic reminder close | 4 | Multi-day browser/API |
| AMEND | Trusted/owner correction, linked reversal/replacement, preserved docs/closure, date distinction, owner alert | 4 | Financial/history + permission assertions |
| WA | Raw HMAC, expected assets, durable ACK, media retrieval, one service number, identity proof, eligible delivery | 4,5 | Signed fixtures + real Meta |
| PARITY | All 18 WEB cases (WEB-01…WEB-18) and all source parity rows; cross-channel revision/confirm race | 1–5 | Parametrized equivalent inputs + browser/live |
| OFFLINE | Scoped local queue, stable request IDs, reconnect/reauth, logout/eviction, last-sync, honest status | 4 | Browser interruption/storage tests |
| OPS | R-01…R-12, durable jobs/outbox, bounded retries, uncertainty, restart and backup restoration | 2–5 | Injected failures + restore drill |
| POLICY | POL-01…POL-09, explicit zero charges, limits, no guessed conversion | 1–4 | Dedicated boundary fixtures |
| LANG | Six-language real-speaker matrix: numbers/names/corrections/replies/PDF/optional TTS | 3,5 | Consented actual recordings and separate output tests |
| HOST | ADK-01…04 and HOST-01…04, queue durability/cold start, finite job recovery/native dependencies | 2,5 | Actual hosted runtime |
| RELEASE | Exact committed deployment provenance, HTTPS, health/smoke, secret scan, documentation and submission constraints | 5 | CI + deployment evidence |

## Critical independent scenarios

1. Two firms with colliding names/IDs must not read or mutate one another through records, jobs, ADK, audio, documents or model candidates.
2. Two confirmations/competing sales never create duplicate money or negative stock, including cross-channel races and timeout after commit.
3. Model output/transcript injection cannot choose another actor, business, arbitrary SQL or bypass preview.
4. Revocation and old preview/hash/expiry must fail at commit even if previously valid.
5. Golden fixture and fee-only contrast reconcile journal, receivable/payable, cash, stock and documents.
6. Reprinting documents and failed outgoing delivery have no economic effect.
7. Closed-period correction preserves originals, adjusts both affected parties and avoids current-day double-counting.
8. Crash/retry across every durable stage returns one eventual financial effect.
9. No-key startup is useful but cannot authenticate a real user through a demo shortcut.
10. Fresh restoration reconstructs authoritative balances, stock, conversation/artifact/document references.
11. Independent collection/payout/settlement drafts cannot allocate the same outstanding debt, payable or advance twice; changed outcomes require a fresh preview.
12. Day-close/revocation races serialize with confirmation: an operation is ordered before closure/revocation or rejected after it, never posted under a stale check.
13. Confirmed opening entries balance against an opening control without inventing current-day cash or income; excess collections use identified unapplied credit.
14. Owner-reviewed duplicate merge (I-10) preserves historical IDs/journals/documents and never silently merges accounts by name/phone.

## Test layers

Domain: exact arithmetic, policy boundaries, unit conversions, allocation/settlement and state transitions.
PostgreSQL: actual RLS roles, composite keys, deferred journal checks, transaction locks/rollback, uniqueness/idempotency and recovery.
API: auth/CSRF/scope/error contracts, typed payloads, file bounds and provider/webhook ingress.
Browser: built frontend, actual backend/DB, complete journeys, 360px layout/accessibility and interruption recovery.
Provider: pinned current contracts plus real SMS, Sarvam, Gemini/ADK and Meta. Mocks cover failures but are not real integration evidence.
Release: Compose/image fresh start, private storage, secrets audit, hosted HTTPS, restarts, queues and restore.

Use pytest/Hypothesis or appropriate equivalent for domain and property/concurrency cases, and Playwright or equivalent browser automation. Choose tools for meaningful verification; do not write assertions that merely repeat implementation formulas.

## Evidence record

Each case records ID, environment, source commit, fixture/input ID, expected result, actual result, command/time, pass/fail/blocked/not-run, redacted artifact link and defect/action if needed.
Record exact test counts/skips and exit status. A successful command must correspond to the intended category; an empty test collection is not a pass.
Real-provider evidence includes actual request/media ID and linked stages without credentials/customer data.
Performance results include warm/cold condition, sample count, p50/p95 and failure rate. Provider support tables are not language accuracy results.
Use fictional/consented data; do not publish private audio or account credentials in public evidence.
