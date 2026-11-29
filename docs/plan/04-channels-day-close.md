# Slice 4 — Team, WhatsApp and the complete trading day

## User outcome

Owner and invited munims perform all authorised daily work on web, optionally continue through one shared TradeScribe WhatsApp number, close the day explicitly and correct finalised records without losing history. Browser interruptions preserve honest, recoverable input states.

## Included work

Finish staff invite acceptance, presets, revocation, business switching, user preferences and scoped histories. Sales, payments and trusted staff have distinct capabilities; only owner closes days/manages staff/settings by default.
Implement separate proof of WhatsApp control using a random single-use expiring website-to-chat challenge. Linked sender maps to verified user/membership; unknown users get onboarding only. Multiple memberships require explicit active-business selection.
Use one service-side Meta Cloud API number. No per-shop Meta app, shared login or group ledger.

Implement GET callback verification and raw-body HMAC validation for POST. Validate expected service/WABA and bounds before routing. Parse batches and status events. Persist durable source/job before ACK locally; hosted edge uses durable R2/queue handoff before ACK.
Retrieve media safely, reuse Sarvam/ADK/draft/domain services, send through durable outbox and retain provider message IDs/status/uncertain send attempts. Delivery failures cannot change accounting. Respect service-window/template restrictions.
All source business workflows work on web. Start a draft on web, amend through linked WhatsApp and confirm the current revision on either channel. One canonical actor/business conversation and persisted ADK session; separate staff do not share an unrestricted raw transcript.

Implement lot carry/return/closure and day-close preview with pending messages, drafts, dispositions and charge completeness. Carry retains lot identity/stock; partial return records only returned quantity; closed/settled status must match actual remaining disposition.
Owner explicitly closes the day. Scheduled reminders and midnight cannot close it. Resolve pending financial drafts and each remaining lot's disposition. An owner may explicitly exclude a failed source-processing item with a recorded reason and a visible close-snapshot exception; exclusion does not mark it processed or waive an unresolved financial draft. Late/offline input after close requires authorised date handling, not silent backdating.
Implement posted/finalised/closed-day amendments using linked reversal/delta/replacement as appropriate. Recompute quantity, commissions, receivables/payables and impacted document revisions together. Preserve old events/documents and original closure. Show actual/effective posting dates and prior-period adjustments separately from today's new trade volume.
Trusted munim amendments generate one logical owner notification; owner permission is checked at confirm. Record reversal is not a real refund.
Implement the source's required owner-reviewed duplicate-party merge (I-10). Require an explicit source/target impact preview and owner confirmation; ordinary/trusted staff cannot merge unless the source permission policy is explicitly changed by the owner. Preserve original party IDs, event/journal references, aliases and document snapshots; use an auditable canonical-resolution mapping rather than rewriting immutable history. Never merge people or application identities automatically by phone/name, and never allow the model to select merge authority.

Add durable in-app notifications, owner's chosen reminder time and pending-work reports. WhatsApp copies require linked eligible recipients/templates; failure does not block web.
For optional farmer delivery, confirm destination and applicable permission before sending the canonical document; no phone is mandatory for internal bookkeeping.

Implement user/business-scoped IndexedDB audio queue when storage is available. Distinguish local queued, server received, processing, clarification, awaiting confirmation, saved and failed. Retry the same client request ID after reauthentication/current-permission checks.
Show cached last-sync time. Explicitly handle unsent recordings and clear/hide private caches on shared-device logout. Storage eviction is not backup; do not claim an unreceived input was saved.

## Suggested parallel assignments

- Primary/domain agent: day-close/amendment transaction, permission rechecks and historical views.
- Channel agent: Meta verification/linking/media/outbox, cross-channel correlation and hosted intake contract.
- Frontend agent: team/day-close/amendment UX, in-app inbox, offline queue and state reconciliation.
- QA agent: web parity matrix, cross-channel races, RBAC and recovery tests.

Shared services already implemented in slices 1–3 must be reused. Do not fork accounting for WhatsApp.

## Acceptance and tests

S4-01 intended verified invite acceptance; wrong phone/expired invitation denied; revocation blocks pending cards and both channels.
S4-02 valid/invalid raw HMAC, wrong service account, batch parsing, duplicate ingress/status and durable ACK failure behavior.
S4-03 real linked WhatsApp note -> same Sarvam/Gemini/domain path -> preview/confirm/receipt; two businesses on same number stay isolated.
S4-04 web revision 1 -> WhatsApp correction revision 2 -> web observes revision 2; revision-1 confirm rejected.
S4-05 race web/WhatsApp confirmations -> one event/journal/canonical receipt.
S4-06 run every parity row in the reference: party, lot, sale, both brokerage modes, clarification, patch/cancel/confirm, collections, advances, payouts, queries, lot/daily patti, carry/return, close, reports, reminders and authorised amendments.
S4-07 owner-only close, pending work review, incomplete dispositions/charges, replayed close and late inputs; reminder never closes day.
S4-08 partial return/carry across business dates maintains quantities and historical lot ID.
S4-09 trusted/owner amendment allowed; sales/payments staff denied; buyer/rate/quantity/cash-mode corrections reconcile and preserve prior documents.
S4-10 prior-period amendment preserves original closure and avoids counting the original sale as a new current-day sale; owner notification logically idempotent.
S4-11 locally queued upload/retry once, conflicting request payload, logout, expired session, revoked business, storage failure/eviction and stale caches.
S4-12 refresh/reopen reconciles current server status; selecting another business never retargets an old draft/queue item.
S4-13 delivery timeout uncertainty and failure, outside-window template handling and optional recipient confirmation leave posted balances unchanged.
S4-14 raw conversation/document/media access is limited to the permitted actor/business context; no staff transcript leakage.
S4-15 required reviewed merge (I-10) preserves all original financial references/history, handles dual farmer/buyer roles and pending drafts safely, rejects cross-business merges and requires current owner confirmation.
S4-16 run WEB-17 microphone stop/cancel/navigation cleanup and oversized-input behavior, plus WEB-18 360px/native-script/tap-record accessibility; keep their explicit source IDs in the evidence table.
S4-17 race sale/payment confirmation against owner day-close and membership revocation; assert ordered outcomes with no posting into an already-closed day or use of revoked authority.
S4-18 close with an owner-excluded failed source item retains the reason/visible exception, does not claim processing success and cannot silently exclude unresolved financial drafts. Crossing midnight leaves the explicit day open until owner close.

## Completion evidence

docs/evidence/slice-4.md links the completed parity matrix, real Meta tests, cross-channel races, day-close/amendment snapshots and offline recovery results. Meta setup blocked by missing credentials is not a passed live test.
