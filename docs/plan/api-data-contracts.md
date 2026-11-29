# Shared API, data and transaction contracts

## Identity and scope

Use UUID domain IDs with workspace-scoped short display refs. Authentication resolves the app user; current membership authorizes a workspace. Client workspace/record IDs select a resource but never grant access.
Construct an immutable request/job actor context in trusted server code. Apply transaction-local PostgreSQL scope and current membership checks; never a global “current shop”. RLS runtime role must not own/bypass protected tables.
Use composite (workspace_id, id) foreign keys for business references. Explicitly separate narrow privileged ingress/identity paths from domain reads. An unlinked sender cannot query records.
Conversation/ADK sessions are keyed by canonical workspace + actor + conversation. Staff business access does not imply raw access to another user's conversation.
Verify web session, CSRF/origin, current membership and capability on reads/mutations. Use opaque secure cookies, hashed session tokens, expiry/revocation and safe logout. Use constant-time secret comparisons where relevant.

## Minimum persistence

| Area | Entities and constraints |
|---|---|
| Identity | app_user, channel_identity, otp_challenge, web_session, workspace, membership, invite, link_challenge |
| Parties/lots | party, party_role, party_alias, lot, arrival, quantity_movement, charge_rule_snapshot, business_day |
| Input/agent | conversation, source_message, artifact, transcript, proposal, draft, draft_revision, confirmation_receipt, scoped ADK sessions/events |
| Accounting | business_event, journal, journal_line, sale, payment, advance, allocation, settlement, opening-control and unapplied-credit dimensions, amendment links |
| Delivery/ops | job, outbox, delivery_attempt/status, notification, reminder schedule, document/snapshot/revision, audit_event |

Every domain row has workspace_id. Global identities/ingress have narrowly documented scope. Store UTC timestamps, Asia/Kolkata local_date/business_day_id, effective date and actual posting date where needed.
Use unique source/provider message identities, client request identities + payload digest, immutable operation IDs, one confirmed draft/revision effect, document version/source snapshot and stable outbox logical delivery keys.
Migrations own RLS, composite constraints, indexes and deferred balanced-journal checks. ADK schema migrations are separately owned.

Model party merges as a business-scoped, versioned canonical-resolution mapping with original references/audit retained. Reject cycles, self/cross-business merges and stale impact previews. Revalidate pending drafts against the new mapping without changing their confirmed economic intent; refresh materially changed previews. Do not rewrite historical journal/event/document IDs.

## Source envelope

Normalize each authenticated input into: source_id, channel, provider_event/message_id or client_request_id, payload_hash, actor context reference, workspace, canonical conversation, reply_to/target ref, received_at, provider_timestamp, kind, original text/artifact ref and schema_version.
Provider timestamp is evidence, not guaranteed recording time. Cross-channel linked inputs reuse canonical workflow IDs.
Repeated identical request ID returns the same intake/result; conflicting content under that ID is rejected. Repeated words with a distinct ID are not automatically another sale or silently discarded.

## Wire types and units

Domain storage uses integer paise, while public API monetary fields use explicitly named signed/unsigned base-10 integer strings such as amount_paise and balance_paise to avoid JavaScript float/precision ambiguity. Ordinary sale/receipt/payout magnitudes are positive; balances, reversal lines and adjustment results may be signed. Quantities, unit rates in rupees and fee percentages are exact decimal strings. Never parse currency with binary floating point.
Use rate_rupees for the normalized command; map the model proposal's rate string explicitly to it. Quantity units and price units are separate validated enums/references. Persist explicit conversions with their unit pair, exact factor, provenance and version; no crate/bag weight inference.
For example, a normalized sale has quantity="12", unit="crate", rate_rupees="340.00", price_unit="crate"; its gross_paise is "408000". A receipt for ₹1,000 has amount_paise="100000". Keep display currency formatting separate from those exact values. The technical default for line gross is exact quantity × rate quantized once to ₹0.01 using ROUND_HALF_UP (₹0.015 -> ₹0.02); snapshot that policy. This fills an unspecified line-rounding detail and leaves the source's cumulative whole-INR commission policy unchanged. A future policy change requires an explicit new snapshot, never historical recalculation.
UUIDs/opaque references are strings, revision counters are bounded integers, timestamps are UTC ISO-8601 strings and business dates are explicit Asia/Kolkata YYYY-MM-DD values. Publish these types in request/response schemas and the frontend client together.

## Interpretation proposal

Strict versioned schema. Candidate fields include intent, target_draft_ref, expected_revision, farmer/buyer mentions or supplied candidate refs, lot ref/crop, quantity/unit, rate/price_unit, payment mode, amount_received, missing fields, ambiguities and evidence spans.
Accept exact numeric strings then parse in code. Model-supplied totals, role, authority, workspace and arbitrary database IDs are untrusted. Reject extra/unsupported action fields and invalid values.
Allow typed tools for scoped party/lot/balance lookup and draft proposals/patches/statement preparation. No general commit_money/execute_sql tool.
Supported intent families cover party/lot/arrival, sale, amend/cancel draft, collection/payout/advance, settlement/return, statement/query, close-day request and amendment proposal.

## HTTP surface

| Route | Contract |
|---|---|
| POST /api/auth/otp/request | Rate-limited SMS challenge, non-enumerating response |
| POST /api/auth/otp/verify | Consume single-use challenge and establish web session |
| POST /api/auth/logout | Revoke session and clear/hide scoped local state |
| POST /api/workspaces | Confirm verified-owner setup |
| GET /api/auth/me | Current authenticated user and permitted memberships |
| GET /api/workspaces/{id} | Current permitted business/configuration |
| PATCH /api/workspaces/{id}/settings | Owner-only settings; audit changes without rewriting snapshots |
| PATCH /api/preferences | User language/notification preferences, independent of business authority |
| POST /api/invites | Owner-scoped identity-bound staff invitation |
| POST /api/invites/{token}/accept | Intended verified identity accepts one valid invitation |
| GET /api/workspaces/{id}/memberships | Owner-scoped team listing |
| PATCH /api/memberships/{id} | Owner changes preset or revokes membership; serialize with pending commits |
| POST /api/link-challenges | Single-use expiring web-to-WhatsApp proof |
| POST /api/messages/audio | Bounded upload, stable client request ID, durable receipt only |
| POST /api/messages/text | Shared interpretation/draft pipeline |
| POST /api/messages/sample | Isolated fictional input using shared validation/posting |
| GET /api/jobs/{id} | Scoped stage/clarification/failure status |
| GET /api/conversations/{id}/events | Scoped cursor timeline and canonical references |
| GET /api/notifications | Durable permitted inbox |
| POST /api/parties/drafts | Proposed profile and ambiguity resolution |
| GET /api/parties | Scoped search/filter with disambiguating details |
| POST /api/parties/merge-drafts | Owner-only I-10 impact preview; shared confirmation with merge capability |
| POST /api/lots/drafts | Proposed intake and charges |
| POST /api/lots/{id}/arrivals/drafts | Separate proposed additional delivery, never overwrite intake |
| GET /api/lots | Scoped search/open stock and lot summaries |
| POST /api/sales/drafts | No-posting sale preview |
| PATCH /api/drafts/{id} | Expected-version patch -> next revision/hash |
| POST /api/drafts/{id}/confirm | Current revision/hash and idempotency key |
| POST /api/drafts/{id}/cancel | Cancel a pending draft |
| POST /api/settlements/drafts | Explicit settlement/recovery preview |
| POST /api/opening-balances/drafts | Confirm dated/source-labelled opening entries without fictional cash flow |
| POST /api/collections/drafts | Buyer/fee receipt, explicit or FIFO allocation and unapplied excess |
| POST /api/payouts/drafts | Farmer payout with available payable/advance distinction |
| POST /api/advances/drafts | Explicit new cash advance, distinct from an opening advance |
| POST /api/cost-payments/drafts | Record settlement of existing labour/transport liability |
| POST /api/lots/{id}/returns/drafts | Explicit non-sale stock return |
| POST /api/lots/{id}/carry/drafts | Carry remaining stock under the same lot ID |
| POST /api/lots/{id}/close/drafts | Explicit lot close after disposition/charge/pending-work checks |
| POST /api/day-close/drafts | Owner preview of day-close and pending work |
| POST /api/amendments/drafts | Authorised immutable correction preview |
| GET /api/parties/{id}/ledger | Scoped deterministic records/allocations |
| GET /api/documents/{id} | Scoped metadata/access to canonical version |
| POST /api/statements | Issue/render from existing posted snapshots; no economic effect |
| POST /api/documents/{id}/delivery-drafts | Optional farmer destination/eligibility preview; confirmation queues delivery only |
| POST /api/documents/{id}/read-out | Optional configured TTS from the canonical snapshot; no economic effect |
| GET /api/reports/{report} | Permission-scoped deterministic business reports |
| GET /api/exports/{export} | Scoped, auditable export; no economic effect |
| GET/POST /webhooks/whatsapp | Verification challenge / signed durable intake |

Claude may add REST resources for UI operations while retaining shared services. Generate/maintain typed clients from validated contracts. Define structured stable error codes and plain-language messages.
Use 409 for stale revision/stock/day/economic result, 403 for denied capability, 422 for invalid facts and 200 with prior receipt for a successful replay. Avoid revealing cross-business record existence; standardize 404/403 semantics.

This inventory fixes operation coverage; the primary may refine resource naming before parallel coding, updating the client and contract together. Every mutating business action still uses the shared typed draft service and current-capability confirmation. Owner-only merge is distinct from ordinary manage_party permission. A delivery-only draft's confirmation creates only an outbox request, never journal/stock effects.

Transport status is explicit: web audio/text intake returns 202 with durable source/job identity and a received state, never a saved-sale claim. Web confirmation returns 200 only after the posting transaction commits (or for its authorized successful replay). WhatsApp webhook HTTP success acknowledges durable intake; asynchronous processing later invokes the same confirmation controller and publishes a saved receipt only after commit. Provider webhook HTTP status is not the business operation's result. Status/document delivery jobs cannot silently confirm drafts.

## Draft and commit

A draft revision records canonical payload, preview result, hash, versioned dependencies, actor/business, creation/expiry and original evidence. Editing supersedes the old revision. Expiry retains content but requires fresh validation.
Bind a draft to its originating authenticated actor and workspace by default. The same linked user may continue it across channels; another staff member cannot read/confirm it just by knowing an ID or having a general sales capability. Owners/trusted staff use their own authorised amendment proposals for posted-record corrections. Any future delegated draft-review policy must be explicit, capability-checked and audited rather than inferred from an opaque button.
Confirmation supplies revision, preview_hash and idempotency_key; opaque channel buttons resolve to the same fields.

In one transaction: resolve current membership -> lock draft and affected aggregates in stable order -> return prior receipt if already committed -> verify revision/hash/expiry/day/authority -> recompute economic and stock result -> return fresh preview if materially changed -> insert immutable business event/stock/journal/allocations -> advance versions -> mark committed -> insert audit + outbox receipt -> commit.

Concurrency includes more than the draft and lot. Coordinate membership revocation and day-close transactionally with posting, using consistent locks or equivalent serialization. Lock/recheck all affected lots, outstanding debt/allocation rows, advances, payable/settlement balances and opening-control state as applicable, in one documented deterministic order. Two independently confirmed drafts with different idempotency keys may compete for the same balance; operation deduplication alone does not protect it. Recompute the complete allocation/recovery/payable preview under those locks; changed effects require a fresh revision rather than a hidden excess credit/new advance. A commit ordered before closure/revocation may finish; one ordered after must fail. Ingestion alone must never block owner access indefinitely while waiting for provider calls.
Use unique operation constraints, locks and durable receipts; no network/provider/PDF work inside financial transactions. Retry serialization/deadlock failures carefully under stable identities.
A posted financial journal must have required nonempty balanced lines, enforced by a deferred database check. Pure stock/profile events may have no journal.
Cancellation, receipt delivery or statement rendering never confirms a draft.

## Accounting matrix

| Event | Debit | Credit |
|---|---|---|
| Full-settlement sale | Buyer receivable | Farmer payable |
| Farmer commission | Farmer payable | Commission income |
| Buyer commission | Buyer receivable | Commission income |
| Farmer labour/transport | Farmer payable | Appropriate cost payable |
| Buyer labour/transport | Buyer receivable | Appropriate cost payable |
| Collection | Money account | Buyer/fee receivable |
| Payout | Farmer payable | Money account |
| New advance | Farmer advance receivable | Money account |
| Advance recovery | Farmer payable | Farmer advance receivable |
| Paid labour cost | Labour payable | Money account |
| Fee-only earned fee | Explicit payer fee receivable | Commission income |
| Opening buyer/fee receivable | Appropriate receivable | Opening balance control |
| Opening farmer advance | Farmer advance receivable | Opening balance control |
| Opening farmer payable | Opening balance control | Farmer payable |
| Separately verified opening cash | Money account | Opening balance control |
| Excess collection above allocated debt | Money account for total receipt | Allocated receivable plus identified party-credit liability |
| Later allocation of existing party credit | Identified party-credit liability | Eligible receivable; no new money receipt |

Opening balance control is a technical balancing account, not current-day income. Each opening amount has its confirmed source/effective date; an opening advance does not invent a present-day outgoing cash movement. An absent/unverified opening cash balance remains visibly incomplete, not zero-certified. The excess-collection row replaces the ordinary collection row for that receipt; never post both for the same money. Identify the excess by party, preserve it for explicit later allocation, and do not invent a refund or commission income. Record payment of transport liability analogously to labour; no new expense category is introduced.

Money is integer paise. Exact decimal rates/quantities use defined line rounding. Baseline commission rounds cumulative lot gross fee HALF_UP to whole INR, storing paise and posting deltas. Snapshot the policy.
Available stock = confirmed arrivals - sales - returns - explicit loss dispositions. No guessed conversions.
Collection allocations must fit eligible debt and preserve explicit unapplied excess. Recovery <= selected outstanding advance and positive available proceeds. Record reversals cannot claim real refunds.

## Lifecycle and durable effects

Input: received -> media_ready -> transcribed -> interpreted -> drafted -> clarification/awaiting_confirmation -> posted, with retry/unsupported/review states.
Draft: collecting -> review_ready -> awaiting_confirmation -> committed, or cancelled/expired/superseded/blocked.
Lot: intake_pending -> open -> ready_to_close -> closed. Carry keeps open; return is a movement.
Day: open -> reviewing_close -> closed -> closed_with_amendments. Reminders cannot transition closure.
Use independent document/delivery states. Failures there do not change posted money.

Job leases/attempts/backoff/next_attempt_at, checkpointed stages and SKIP LOCKED support recovery. Separate transcription, draft, commit, document and outbox idempotency keys.
Serialize turns per actor conversation; financial locks span competing users. Track uncertain outbound acceptance and reconcile callbacks instead of blind resend.
