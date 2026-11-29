# Slice 4 evidence — team, WhatsApp, complete trading day

| Check | Result |
|---|---|
| Day close: owner only; blocks on pending economic drafts, failed sources (exclusion with reason kept in snapshot), unsettled stock; snapshot hash; replay same receipt; second close 409; reminders never close; posting after close 409 `day_closed` | pass (`test_s4_dayclose.py`) |
| Races: confirm vs day close, confirm vs membership revocation — one consistent order | pass |
| Lot carry keeps lot id and stock; lot close requires zero stock / no pending drafts / settled sales | pass |
| WhatsApp webhook: raw-body HMAC (valid/invalid/tampered/unsigned), wrong phone_number_id 400, oversize 413, unconfigured 503/404; durable store before 200; duplicate delivery/message dedupe; unknown sender onboarding only; single-use expiring link codes; multi-membership explicit choice; button confirm carries revision/hash; stale tap rejected; web vs WhatsApp race one effect; outbound uncertain never resent; 24 h window/template path | pass with signed fixtures and fake transport (`test_s4_whatsapp.py`); live Meta test skipped — credentials not yet provided |
| Linked WhatsApp text/audio routed through the shared `ingest_source` pipeline; follow-up sends draft cards/clarifications via the outbox | pass (fake transport) |
| Amendments for sale, collection, payout, advance, cost payment, settlement, lot return, intake/arrival quantity, opening balances via linked reversal + replacement; prior-period correction effective on original day, posted today; impossible correction aborts atomically; trusted-munim correction → one owner notification | pass (`test_s4_amend_merge.py`, `test_accounting_reversal.py`) |
| Owner-reviewed party merge (I-10): owner only; self/cross-business/cycle/repeat rejected; stale mapping needs fresh preview; history not rewritten | pass |
| Browser (s4-*.spec.ts) | pass: close day with carry forward, lot actions, staff invite/accept/revoke with munim losing access, notifications, WhatsApp unconfigured state, offline queue (real and mocked), axe + 360px |

Open: live Meta/WhatsApp gate (credentials pending); merge blocks while drafts mention the duplicate rather than revalidating them; reports do not yet resolve merged canonical ids.
