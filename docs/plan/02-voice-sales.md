# Slice 2 — Voice, clarification and reliable sale posting

## User outcome

An authorised user records a real browser voice note, reviews a short sale preview, corrects an individual field and explicitly confirms it. The saved sale updates stock, buyer dues, farmer position and cash receipt where applicable exactly once.

## Included work

Implement explicit tap-start/stop and hold-to-talk with visible duration, stop/cancel and microphone track cleanup. Select supported MIME type at runtime. Handle denial, missing device, interruption and unsupported capture with typed entry/authorised upload fallback.
Upload bounded audio with a stable client request ID. Store the original privately and acknowledge only after durable input/job acceptance. Keep per-user/business conversation/job status visible. Longer notes are preserved and rejected with a shorter-note request, never truncated.
Validate actual file bytes/MIME, size and duration. Run bounded FFmpeg conversion outside request/financial transactions only when needed. Set subprocess timeouts/resource limits and prevent untrusted filenames/URLs from becoming shell input.

Build Sarvam adapter (candidate saaras:v4; verify actual current contract), with scoped keyterms/language hints and no secret logging. Preserve original audio, raw transcript, stage timestamps and provider metadata. The language score is not field-accuracy proof.
Run a real Gemini-backed Google ADK Runner with typed query/proposal tools and persistent DatabaseSessionService. Scope sessions by canonical conversation, workspace and actor. Serialize turns for that scope and preserve across restarts.
The model proposes validated intents/fields. Resolve party/lot identities in Python, compute money/stock in deterministic services and ask only for missing details. No arbitrary SQL or financial commit tool.

Support sale draft, patch, cancel, query, partial note completion and proposed party creation before returning to the original sale. Explicit reference -> reply target -> unique scoped candidate -> clarification. Never infer ambiguous “previous one”, “haan” or “same as before”.
A note has at most ten identifiable instructions. Oversized batches request a split without partial posting. Independent proposals can be reviewed separately; later instructions cannot silently confirm earlier ones.
Corrections create a new revision/hash/expiry. A stale card/button cannot confirm the new payload. Suspected repeated wording with a new message ID asks whether this is another sale.

Implement atomic sale/charge/stock/journal/audit/outbox posting. Cash sale includes its receipt in the same transaction. Credit sale creates the correct receivable. Recheck permission, stock/day/version/economic effect under locks at confirmation.
The saved receipt is authoritative for posting. An upload acknowledgement, model response or delivery tick is not a saved sale.

## Suggested parallel assignments

- Primary/domain agent: posting controller, row locks, stock and shared financial transaction.
- Voice/agent agent: audio validation, Sarvam/Gemini/ADK tools, scoped sessions and durable stages.
- Frontend agent: capture, processing timeline, clarification, editable preview and saved receipt.
- QA agent: concurrency/replay/authority tests, browser capture behavior and failure injection.

The primary owns proposal schema and source-operation identities so retries do not duplicate drafts.

## Core scenarios

- “Ramesh ka tamatar, barah crate, teen sau chalees, Salim bhai, udhaar” becomes a candidate 12 crates × ₹340 = ₹4,080 sale.
- Missing rate retains the draft and asks only for rate. A follow-up supplies it to the intended draft.
- “Rate teen sau tees” changes only the intended rate, previews the new effect and invalidates the old card.
- Two plausible Ramesh/lot candidates require a choice. Unknown buyer creation is confirmed before the sale resumes.
- Say “haan” with two pending previews: ask which one. Clicking confirm twice returns the same saved event.
- Two users try to sell more than remaining stock concurrently: committed total never oversells.
- Provider timeout leaves retryable processing; typed/manual input still uses the same financial rules.

## Acceptance and tests

S2-01 real microphone -> original artifact -> real Sarvam transcript -> real Gemini/ADK proposal -> preview -> confirmed event, with linked evidence.
S2-02 unit tests for proposal parsing/strict schema and independent expected domain results; reject invalid values, unsupported intents and extra authority fields.
S2-03 PostgreSQL integration tests for duplicate requests with same payload, conflicting payload under the same request ID, repeated commit keys and different keys for the same confirmed draft revision.
S2-04 concurrent confirmations/sales against shared lot; balanced nonempty financial journals; no negative stock.
S2-05 stale revision/hash, expiry at or after 30 minutes, revoked authority, changed fees/stock/day and material recomputation require rejection/fresh preview.
S2-06 cancel, ambiguity, multiple drafts, party continuation and incomplete note states remain resumable after restart.
S2-07 crash after STT, after draft creation and after successful commit resumes without duplicated work/effect.
S2-08 Sarvam/Gemini 429/timeout/5xx use bounded retry; permanent failure and exhausted quotas are visible; no invented transcript or success.
S2-09 ADK session persistence, cross-business/actor isolation, replayed tool IDs and malicious transcript instructions cannot bypass domain rules.
S2-10 cash sale receipt is atomic and a later payment cannot collect the same already-paid sale twice.
S2-11 preserve >30-second originals; enforce ten-instruction bound; no silent truncation or partial posting.
S2-12 real capture denial/interruption/MIME tests; mocked audio injection is labelled synthetic and does not pass the real-device gate.
S2-13 another authorised staff member in the same business cannot read/confirm an actor-bound draft by ID; the same linked user can continue/confirm it across channels after current permission checks.

## Completion evidence

docs/evidence/slice-2.md records fixture values, exact commands/results, concurrency counts, linked redacted voice evidence and live-provider status. Record actual model/SDK IDs and latency. Do not report sample-button behavior as real transcription.
