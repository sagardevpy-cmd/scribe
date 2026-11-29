# Slice 1 integration contract

Status: agreed by the primary before parallel work. Changes require the primary to update this file and notify affected owners. Refines api-data-contracts.md; it does not replace it.

## Stack and versions

- Backend: Python 3.12, uv-managed `backend/pyproject.toml` + `backend/uv.lock`. FastAPI, Pydantic v2, pydantic-settings, SQLAlchemy 2 (async) with psycopg 3, Alembic. pytest, pytest-asyncio, httpx, Hypothesis. Google ADK, Sarvam and Gemini are added in slice 2.
- Frontend: Node 22 LTS in Docker (local node may be newer), Vite, React, TypeScript (strict), Tailwind CSS v4, React Router, TanStack Query. Playwright for browser tests. `frontend/package.json` + `frontend/package-lock.json`.
- Database: PostgreSQL 16 (`postgres:16-alpine`).
- Pin exact versions in lockfiles. Record notable choices in DECISIONS.md through the primary.

## Repository layout and ownership

| Path | Owner |
|---|---|
| `backend/**` (app, migrations, tests, pyproject, uv.lock) | Backend agent |
| `frontend/**` (app, e2e specs, package files, playwright config) | Frontend agent |
| `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `.env.example`, `.github/**`, `scripts/**`, `README.md`, `infra/**` | Infra/QA agent |
| `docs/plan/**`, `CLAUDE.md`, `AGENTS.md`, `docs/evidence/**` | Primary |

Agents may read anything and must not edit outside their paths. Request cross-path changes from the primary.

## Runtime shape

- One image. `app` service: `uvicorn app.main:app --host 0.0.0.0 --port 8000` serving `/api/**`, `/webhooks/**` and the built SPA from `FRONTEND_DIST` (default `/app/frontend_dist`) with history fallback to `index.html`. `worker` service: `python -m app.worker`. `migrate` one-shot service: `python -m app.migrate` (advisory-locked Alembic upgrade, then role grants); app and worker depend on it completing successfully.
- `db`: postgres:16-alpine, named volume, not published to the host by default. An init script creates roles (below). Compose must start with no `.env` file: every variable has a safe local default via `${VAR:-default}` interpolation.
- Shared private artifact volume mounted at `ARTIFACT_ROOT` (default `/data/artifacts`) on app and worker.
- Test database: `scripts/test-db.sh up|down|url` runs `postgres:16-alpine` as container `scribe-testdb`, bound to `127.0.0.1:55432`, applying the same role init SQL. Backend tests read `TEST_DATABASE_URL` (superuser, for setup), `TEST_DATABASE_MIGRATION_URL` (scribe_owner) and `TEST_DATABASE_URL_APP` (scribe_app). `scripts/test-db.sh url` prints export lines for all three.

## Database roles and isolation

- `scribe_owner`: owns schema objects, runs migrations. LOGIN, NOSUPERUSER, NOBYPASSRLS.
- `scribe_app`: runtime role used by app and worker. LOGIN, NOSUPERUSER, NOBYPASSRLS, not owner of any table; granted only needed DML. Every table with `workspace_id` has `ENABLE` and `FORCE ROW LEVEL SECURITY`.
- Role init SQL lives at `backend/db/init/00-roles.sql` (backend owns it; infra mounts it into `db` and `scribe-testdb`). Local default passwords are development-only literals; production reads from env.
- Scope is transaction-local only: `SELECT set_config('app.workspace_id', :ws, true)`, `set_config('app.user_id', :uid, true)`. Never session-level `SET`. RLS policies compare `workspace_id = nullif(current_setting('app.workspace_id', true), '')::uuid`. Missing scope returns zero rows / rejects writes.
- Identity tables (`app_user`, `channel_identity`, `otp_challenge`, `web_session`, `invite` token lookup) are reached only through the identity service module. `membership` and `workspace` policies also allow rows where the member `user_id` equals `app.user_id`, so `/api/auth/me` can list a user's businesses without a workspace scope; use a `SECURITY DEFINER` helper owned by scribe_owner to avoid recursive policies.
- Composite foreign keys: every domain table has `UNIQUE (workspace_id, id)`; references use `(workspace_id, x_id) REFERENCES t (workspace_id, id)`.
- Journals: deferred constraint trigger (`DEFERRABLE INITIALLY DEFERRED`) asserts each posted journal has at least two lines and sum(debit) = sum(credit) > 0.

## Wire conventions

- JSON. Money fields end in `_paise` and are base-10 integer strings (`"408000"`). Quantities, rates (`rate_rupees`) and percents are exact decimal strings. Business dates `YYYY-MM-DD` (Asia/Kolkata); timestamps UTC ISO-8601 with `Z`. IDs are UUID strings; display refs are short strings (`F-104`, `B-031`, `L-0012`, `R-0007`).
- Errors: `{"error": {"code": "<stable_snake_case>", "message": "<plain language>", "details": {}}}`. Status semantics: 401 `not_authenticated`; 403 `forbidden` (missing capability); 404 `not_found` (also for other-business IDs; never reveal existence); 409 `stale_revision` | `preview_changed` | `draft_expired` | `draft_not_confirmable` | `workspace_mismatch` | `insufficient_stock`; 422 `validation_failed` with `details.fields: {field: message}`; 429 `rate_limited`; 503 `provider_unavailable` with `details.provider`.
- Auth cookies: `ts_session` (HttpOnly, SameSite=Lax, Secure when `APP_ENV=production`, opaque random token; DB stores SHA-256 only). CSRF: double-submit cookie `ts_csrf` (readable) set by any GET under `/api/` when missing; every mutating `/api/**` request must send header `X-CSRF-Token` equal to the cookie, and `Origin` (when present) must match `APP_BASE_URL` or the request host. Mismatch → 403 `csrf_failed`.
- Workspace scope: workspace-scoped routes require header `X-Workspace-Id`. The server verifies current active membership and capability every request; the header selects, never grants. Draft operations act on the draft's own stored workspace; if the header differs → 409 `workspace_mismatch`.

## Endpoints (slice 1)

### Platform
- `GET /api/health` → `{"status":"ok"}` (liveness, no DB).
- `GET /api/ready` → 200/503 `{"status":"ready"|"not_ready","database":bool,"migrations":"<alembic head>"|null,"worker":{"last_heartbeat_at":ts|null,"healthy":bool}}`.
- `GET /api/config` → `{"app_env":str,"providers":{"sms":{"configured":bool,"provider":"twilio"|"log"|null,"label":str},"speech":{"configured":bool},"model":{"configured":bool},"whatsapp":{"configured":bool}},"sample_mode_available":true}`. No secrets.

### Auth
- `POST /api/auth/otp/request` `{"phone":"+919812345678"}` → 202 `{"challenge_id","expires_at","resend_available_at"}`. Same response shape whether or not the phone is known. 503 `provider_unavailable` when no SMS adapter is configured. 429 `rate_limited`. 422 for an invalid E.164 Indian/international number.
- `POST /api/auth/otp/verify` `{"challenge_id","code"}` → 200 `Me` and sets cookies. Wrong/expired/consumed/attempts-exhausted all → 400 `otp_invalid` (generic). Max 5 attempts, 10-minute expiry, single use, resend no sooner than 30 s, per-phone and per-IP hourly caps.
- SMS adapters: `twilio` (Twilio Verify: Twilio generates and checks the code), `log` (only when `APP_ENV != production`; app generates a random 6-digit code, stores an HMAC digest with `OTP_HMAC_SECRET`, logs the code at WARNING labelled `DEV OTP`), `test` (in-memory, tests only). Unset → unavailable. There is never a fixed or universal code.
- `POST /api/auth/logout` → 204; revokes the session row, clears cookies.
- `GET /api/auth/me` → 200 `Me` | 401.
  - `Me = {"user":{"id","display_name":str|null,"phone_masked":"+91******4567","preferred_language":str|null,"is_sample":bool},"memberships":[{"membership_id","workspace_id","workspace_name","role_preset":"owner"|"sales"|"payments"|"trusted","capabilities":[str],"is_sample":bool}]}`.
- `POST /api/sample/session` → 200 `Me`. Creates a fresh fictional sample user and sample workspace (`is_sample=true`, name `Sample Mandi Traders (fictional)`), seeded with fictional parties and explicit sample charges labelled as sample. Sample sessions can only resolve memberships in sample workspaces, and real sessions never in sample ones (server enforced, plus `workspace.is_sample` check in the membership resolver). Rate-limited per IP.

### Capabilities
`owner`: all of `record_arrivals, record_sales, record_payments, settle, manage_parties, merge_parties, amend_finalised, close_day, manage_settings, manage_staff, view_reports`. `sales`: `record_arrivals, record_sales, manage_parties`. `payments`: sales + `record_payments, settle`. `trusted`: payments + `amend_finalised`. Independent broker workspace owner = owner.

### Workspaces
- `POST /api/workspaces` (authenticated real user) body:
  ```json
  {"business_name":"Sharma Traders","mandi_city":"Azadpur, Delhi","shop_ref":null,
   "configuration":"commission_agent","preferred_language":"hi","day_close_reminder_time":"20:00",
   "charges":{
     "commission":{"payer":"farmer","farmer_percent":"6","buyer_percent":"0"},
     "labour":{"basis":"per_unit","payer":"farmer","rate_rupees":"5.00","unit":"crate"},
     "transport":{"basis":"per_lot_confirmed","payer":"farmer"}}}
  ```
  `configuration`: `commission_agent` | `independent_broker`. `commission.payer`: `farmer` | `buyer` | `both` | `none`; percents must agree with payer (zero on a non-paying side; `none` ⇒ both zero; explicit `"0"` allowed). `labour.basis`: `none` | `per_unit` (needs `rate_rupees`, `unit`) | `flat_per_lot` (amount confirmed per lot). `transport.basis`: `none` | `per_lot_confirmed`. Every charge block is required — no defaults are filled server-side. Languages: `hi, en, te, ta, mr, pa, bn`. → 201 `Workspace`; creator becomes `owner`.
- `Workspace = {"id","business_name","mandi_city","shop_ref","configuration","timezone":"Asia/Kolkata","preferred_language","day_close_reminder_time","charges":{...as above},"setup_status":"active","is_sample":bool,"settings_version":int,"created_at"}`.
- `GET /api/workspaces/{id}` → `Workspace` (member). `PATCH /api/workspaces/{id}/settings` (owner, `manage_settings`) partial body + `expected_settings_version` → `Workspace`; audited; never rewrites existing lot charge snapshots.

### Staff (modelled now; full journeys in slice 4)
- `POST /api/invites` (`manage_staff`) `{"phone","role_preset"}` → 201 `{"invite_id","token","invite_url","expires_at"}` (token shown once; DB stores hash; 7-day expiry).
- `POST /api/invites/{token}/accept` → 200 `Me`; only when the session's verified phone equals the invite's intended phone and the invite is unexpired/unaccepted/unrevoked; otherwise 404.
- `GET /api/workspaces/{id}/memberships` (`manage_staff`) → `{"items":[{"membership_id","user":{"id","display_name","phone_masked"},"role_preset","status":"active"|"revoked","created_at"}]}`.
- `PATCH /api/memberships/{id}` (`manage_staff`) `{"role_preset"?, "status"?: "revoked"}`; owner cannot revoke the last owner. Takes a row lock on the membership (serializes with confirmations).

### Drafts (shared)
- `Draft = {"id","workspace_id","kind":"party_create"|"lot_intake"|"lot_arrival"|"opening_balance","status":"awaiting_confirmation"|"blocked"|"committed"|"cancelled"|"expired"|"superseded","revision":int,"preview_hash":str,"expires_at":ts,"payload":{...},"preview":{"summary":str,"effects":[...],"journal_lines":[{"account","party_ref":str|null,"debit_paise","credit_paise"}],"warnings":[str],"missing_fields":[str],"candidates":[Party]?,...kind-specific},"can_confirm":bool,"receipt":Receipt|null,"created_at"}`.
- `status=blocked` when `missing_fields` is non-empty; `can_confirm=false`.
- `GET /api/drafts/{id}`; `PATCH /api/drafts/{id}` `{"expected_revision":int,"patch":{...payload fields}}` → new revision, new hash, new 30-minute expiry, old revision superseded; stale → 409 `stale_revision`.
- `POST /api/drafts/{id}/confirm` `{"revision":int,"preview_hash":str,"idempotency_key":str}` → 200 `{"receipt":Receipt,"draft":Draft}`. Replay of the same key/draft returns the same receipt with 200. Expired → 409 `draft_expired` (content kept). Recomputed preview differs → 409 `preview_changed` with `details.draft` = refreshed draft at a new revision.
- `POST /api/drafts/{id}/cancel` → `Draft` (no economic effect).
- `Receipt = {"id","short_ref":"R-0007","draft_id","kind","business_event_id","summary":str,"created_at","result":{"party":Party}|{"lot":Lot}|{"opening_balance":{...}}}`.
- Confirmation transaction order (one DB transaction): resolve membership with `FOR SHARE` lock → lock draft `FOR UPDATE` → existing receipt? return it → check revision/hash/expiry/capability → lock affected aggregates in stable order (lot rows by id, then party rows by id) → recompute preview and compare hash → insert business_event, quantity movements, journal + lines, domain rows → mark draft committed → insert receipt, audit_event, outbox row → commit.

### Parties
- `Party = {"id","short_ref","display_name","original_script_name":str|null,"roles":["farmer"|"buyer"],"locality":str|null,"description":str|null,"phone":str|null,"aliases":[str],"version":int,"created_at"}`. Farmer refs `F-101…`, buyer `B-001…`, dual-role uses its first role prefix.
- `GET /api/parties?q=&role=` → `{"items":[Party]}`; search over normalised display name, original script, aliases, locality, phone digits; case/diacritic-insensitive.
- `POST /api/parties/drafts` `{"display_name","original_script_name"?,"roles","locality"?,"description"?,"phone"?,"aliases"?}` → 201 `Draft(kind=party_create)`. `preview.candidates` lists same-normalised-name or same-phone parties. If a same-name candidate exists and neither locality nor description is given, `missing_fields=["locality"]`. Confirming creates a new party; using an existing candidate is a client choice that cancels the draft. Never merges.

### Lots and arrivals
- Units: `crate`, `peti`, `bag` (whole counts) and `kg`, `quintal` (decimals up to 3 places). Quantity > 0.
- `POST /api/lots/drafts` `{"farmer_id","crop","quantity","unit","advance_context":{"kind":"none"|"existing"|"new_cash","amount_paise"?: str},"transport_paise"?: str,"labour_flat_paise"?: str}` → `Draft(kind=lot_intake)`. `transport_paise` required (may be `"0"`) when transport basis is `per_lot_confirmed`; `labour_flat_paise` required when labour basis is `flat_per_lot`. Labour per_unit with a different unit than the lot → `missing_fields` (no conversion). `advance_context.kind=existing` only notes an already recorded advance (no posting); `new_cash` posts Dr farmer_advance_receivable / Cr cash for that amount. Preview: `{"proposed_lot_ref","farmer":Party,"crop","quantity","unit","charge_snapshot":{...},"handling_charges":[{"category":"labour"|"transport","payer","basis","amount_paise"}],"stock_before":"0","stock_after":"40","journal_lines":[...]}`.
- `POST /api/lots/{id}/arrivals/drafts` `{"quantity","transport_paise"?}` → `Draft(kind=lot_arrival)`; separate arrival + movement, never overwrites intake; labour per_unit applies to the new quantity.
- `Lot = {"id","short_ref","farmer":{"id","short_ref","display_name"},"crop","unit","status":"open","received_quantity","available_quantity","arrivals":[{"id","quantity","confirmed_at","receipt_ref"}],"charge_snapshot":{...},"created_at"}`.
- `GET /api/lots?status=&q=` → `{"items":[Lot]}`; `GET /api/lots/{id}` → `Lot`.
- Handling charge postings follow the accounting matrix (farmer-borne: Dr farmer_payable / Cr labour_payable or transport_payable). Zero charges and no advance → stock-only event, no journal.

### Opening balances
- `POST /api/opening-balances/drafts` `{"party_id","kind":"buyer_receivable"|"farmer_advance"|"farmer_payable","amount_paise","effective_date","source_note"}` → `Draft(kind=opening_balance)`; posts against `opening_balance_control` per the matrix; amount > 0; effective_date not in the future.
- `GET /api/parties/{id}/balances` → `{"party_id","balances":{"buyer_receivable_paise","farmer_payable_paise","farmer_advance_paise","party_credit_paise"},"opening_status":"known"|"unknown"}` (signed strings; `unknown` until an opening entry or explicit "none" is recorded — `POST /api/opening-balances/none` `{"party_id"}` marks it known-zero, audited).

### Operations
- `job` and `outbox` tables with lease/attempt/backoff/`next_attempt_at`; worker claims with `FOR UPDATE SKIP LOCKED`, writes a heartbeat row every 10 s, and handles a `noop`/`receipt_outbox` kind in slice 1 (marks receipt outbox rows `delivered_internal`).
- Local artifact adapter: `put(workspace_id, bytes, content_type) -> artifact row (sha256, size, path)`; files under `ARTIFACT_ROOT/<workspace_id>/<uuid>`; never served publicly.

## Accounts (ledger codes)
`cash`, `upi`, `bank`, `buyer_receivable`, `farmer_payable`, `farmer_advance_receivable`, `commission_income`, `labour_payable`, `transport_payable`, `fee_receivable`, `party_credit`, `opening_balance_control`. Party dimension on receivable/payable/advance/credit lines.

## Acceptance tests owned in slice 1
S1-01…S1-11 from 01-foundation.md. Backend: S1-02…S1-10 against real PostgreSQL using `scribe_app` for runtime assertions (no SQLite). Frontend/Playwright: S1-11 plus journeys 1–5 against the built app and real PostgreSQL. Infra: S1-01 fresh no-`.env` start and CI wiring.

## Draft kind registry (fixed for slices 2–4)

| kind | Owner | Route |
|---|---|---|
| `party_create`, `lot_intake`, `lot_arrival`, `opening_balance` | slice 1 | existing |
| `sale` | s3-accounting | `POST /api/sales/drafts` |
| `collection` | s3-accounting | `POST /api/collections/drafts` |
| `payout` | s3-accounting | `POST /api/payouts/drafts` |
| `advance` | s3-accounting | `POST /api/advances/drafts` |
| `cost_payment` | s3-accounting | `POST /api/cost-payments/drafts` |
| `settlement` | s3-accounting | `POST /api/settlements/drafts` |
| `lot_return` | s3-accounting | `POST /api/lots/{id}/returns/drafts` |
| `lot_carry` | s4-channels | `POST /api/lots/{id}/carry/drafts` |
| `lot_close` | s4-channels | `POST /api/lots/{id}/close/drafts` |
| `day_close` | s4-channels | `POST /api/day-close/drafts` |
| `amendment` | s4-channels | `POST /api/amendments/drafts` |
| `party_merge` | s4-channels | `POST /api/parties/merge-drafts` |
| `document_delivery` | s3-docs (optional) | `POST /api/documents/{id}/delivery-drafts` |

Frontend `DraftKind` union in `frontend/src/api/types.ts` is owned by s23-frontend and lists all of these. Voice intake types (`state`, `draft_ids`, structured `error`) live only in `frontend/src/api/voice.ts`; other features import them.

## Additional routes added during slices 2–4 (inventory addendum)

`GET /api/business-days/current`, `GET /api/business-days`, `GET /api/business-days/{date}`; `POST /api/notifications/{id}/read`, `POST /api/notifications/read-all`; `GET /api/preferences`; `GET /api/channel-identities`, `POST /api/channel-identities/whatsapp/unlink`; `GET /api/conversations/current`; `GET /api/messages/samples`; `GET /api/documents`; `GET /api/party-merges`; `GET /api/parties/{id}/canonical`; `GET /api/sales/{id}`; `GET /api/parties/{id}`. Exports use `GET /api/exports/{export}.csv?from=&to=`.

## Stable error codes added

401 `invalid_signature` (webhook), 400 `rejected` (webhook payload), 413 `payload_too_large` (webhook), 503 `not_configured` / `whatsapp_not_configured`, 413 `audio_too_large`, 415 `unsupported_audio`, 409 `idempotency_conflict`, 409 `idempotency_key_reused`, 409 `last_owner`, 409 `day_closed`; asynchronous job error/state codes `too_long` / `audio_too_long`, `provider_unavailable`.

## Late additions (final audit reconciliation)

- Error codes: 422 `party_merged` (`details.fields`, `details.canonical_party_ids`); 409 `already_merged`, `merge_cycle`, `already_amended`, `already_reversed`, `amendment_exceeds_balance`, `reversal_blocked`, `already_carried`, `nothing_to_carry`, `lot_not_open`/`lot_*` disposition codes, `day_already_closed`, `document_not_rendered`; allocation/party-credit changes at confirm return 409 `preview_changed` with a refreshed draft.
- `GET /api/parties?include_merged=true`; `GET /api/parties/{id}/balances` adds `merged_sources` and `aggregated_balances` (D36).
- `GET /api/jobs/{id}` adds `reply`: server-generated assistant text ("Draft ready (not saved yet) …" or the clarification question); clients show it verbatim and never compose a "saved" message from intake state.
- Draft kinds with `ECONOMIC = False` (only `document_delivery`) may confirm after day close; they never post journals or stock.
- `GET /api/documents/{id}/pdf` (authenticated download). `POST /api/documents/{id}/read-out` is not implemented (TTS disabled, D34).
- `POST /api/unit-conversions` (owner-only explicit conversion record; POL-07/D18).
- Runtime: the image starts `python -m app.release.serve` (migrations when RUN_MIGRATIONS_ON_START, uvicorn on `${PORT:-8000}`); ARTIFACT_BACKEND is `local` or `postgres` (R2 not implemented, D35).

## Day activity feed (D40 read-only sections)

`GET /api/workspaces/{workspace_id}/activity?date=YYYY-MM-DD&kind=&lot_id=&party_id=&limit=&cursor=`. The workspace comes from the path, so the endpoint needs no `X-Workspace-Id` header. It requires the `view_reports` capability (403 otherwise; a non-member gets the usual membership refusal). `date` defaults to today in Asia/Kolkata. `kind` is one of `arrival|sale|money|lot|correction|day`. `limit` is 1–200 (default 50). `cursor` is the opaque `next_cursor` from the previous page. A bad date, kind, limit or cursor returns 422 `validation_failed`. The endpoint only reads; drafts never appear (`excludes_drafts: true`).

```json
{
  "workspace_id": "uuid", "date": "2026-11-29", "lot_id": null, "party_id": null, "day_status": "open", "kind": null, "excludes_drafts": true,
  "items": [{
    "kind": "sale", "subtype": "full_settlement",
    "id": "uuid", "event_id": "uuid", "short_ref": "R-0007",
    "occurred_at": "2026-11-29T06:12:01.123456Z", "business_date": "2026-11-29", "posting_date": "2026-11-29",
    "parties": [{"id": "uuid", "short_ref": "F-104", "name": "Ramesh", "role": "farmer"},
                {"id": "uuid", "short_ref": "B-001", "name": "Salim", "role": "buyer"}],
    "lot": {"id": "uuid", "short_ref": "L-0001", "crop": "Tomato", "quantity": "40", "unit": "crate"},
    "quantity": "12", "unit": "crate", "rate": "340.00", "amount_paise": "408000", "payment_mode": "credit", "direction": null,
    "receipt_id": "uuid", "draft_id": "uuid", "source": "voice", "source_message_id": "uuid", "source_channel": "whatsapp",
    "reversed": false,
    "detail": {"deal_mode": "full_settlement", "farmer_fee_paise": "24500", "buyer_fee_paise": "0"}
  }],
  "next_cursor": null,
  "totals": {
    "arrivals_count": 2, "arrival_quantity_by_unit": {"crate": "50"},
    "sales_count": 3, "sales_value_paise": "1322000", "fee_only_value_paise": "0",
    "collected_paise": "1094000", "paid_out_paise": "50000", "advances_paise": "100000",
    "intake_advances_paise": "50000", "costs_paise": "15000", "commission_paise": "79300",
    "party_credit_applied_paise": "0"
  }
}
```

- Subtypes:
  - `arrival`: `lot_intake` (new lot) or `lot_arrival`.
  - `sale`: `full_settlement` or `fee_only`.
  - `money`: `collection`, `payout`, `advance`, `cost_payment` or `settlement`.
  - `lot`: `lot_return`, `lot_carry` or `lot_close`.
  - `correction`: `amendment` or `party_merge`.
  - `day`: `day_close`.
- `id` is the record's own id (the sale, payment, arrival, settlement, stock return, carry, closure, amendment link, merge or close snapshot). `short_ref` is the confirmation receipt reference, or null when no receipt exists (for example an amendment replacement). To open the receipt, use `draft_id` (`/w/:ws/drafts/:draft_id` shows `draft.receipt`).
- Ordering is newest first by event posting time. Within one event the main record comes before what it produced: a cash sale yields a `sale` item, then a `money/collection` item with `detail.sale_id`; a lot intake that hands over new cash yields an `arrival` item, then a `money/advance` item with `detail.source = "lot_intake"`.
- `business_date` is the effective business date. Corrections are listed on the day they were posted, and `detail.original_effective_date` and `detail.prior_period` keep the original date. `day_close` uses the closed date.
- `reversed: true` marks a record that an amendment later reversed. It stays visible because history is never edited, and it is excluded from `totals`.
- Value formats: money is an integer-paise string. `quantity` and `rate` are exact decimal strings, and `rate` is rupees per unit with two decimals. `lot.quantity` is the lot's received total net of amendments. Only the two counts are JSON numbers.
- `source` values:
  - `voice` or `text`: a linkable source message exists.
  - `system`: an event with no draft.
  - null: confirmed through the draft API with no source message.
- `totals` cover the whole date, ignore `kind` and `cursor`, and come from `day-summary`:
  - `collected` = cash+upi+bank collections, so cash-sale receipts are included.
  - `paid_out` = payouts. `advances` = advance payments. `costs` = cost payments.
  - `commission` = `commission_accrued_paise`.
  - `sales_value` includes fee-only produce value, which is informational and not broker money; it is repeated in `fee_only_value_paise`.
  - `intake_advances_paise` is new cash given at lot intake, which day-summary shows only in `money_by_account`.
- Pagination is keyset over (posting time, event, order within the event, id). Each record type is queried in SQL after the cursor, with LIMIT limit+1, and the results are merged, so cursors stay stable while new records arrive.
- `day_status` is the `business_day.status` for the date (`open|reviewing_close|closed|closed_with_amendments`), or null when no business day row exists for it.
- `direction` applies to money items only: `in` for collection; `out` for payout, advance and cost_payment; null for settlement and for every non-money item. `amount_paise` is always unsigned.
- `source_channel` is the linked source message's channel (`web|whatsapp|sample`), or null when no message is linked.
- `kind` filters by these six groups. There is no ascending-order option: clients that show time ascending reverse each day's list themselves.
- History filters `lot_id=` and `party_id=` (uuids; 404 if not in this business, 422 if malformed) can be combined with each other, with `kind` and with `date`. Without `date` they span all dates; the plain feed defaults `date` to today. Under either filter `totals` is null. `date` and `day_status` are null unless a date was given. `lot_id`/`party_id` echo the filter.
  - Lot history: arrivals, intake advance, sales, money rows linked to the lot (a cash-sale receipt; a cost payment only when it names the lot), settlement, return/carry/close, and amendments of any of those.
  - Party history: arrivals and lot events of the party's lots, sales as farmer or buyer, payments to or from the party, settlements, merges naming the party, and amendments of any of those (including opening balances). Opening balances themselves and `day_close` are not listed. Records of a party merged into this one are not folded in.

## Undo a recorded entry (D41)

`POST /api/workspaces/{workspace_id}/receipts/{draft_id}/undo` reverses one recorded entry. `draft_id` is the recorded entry's draft id, the same as `draft_id` in activity items and `receipt.draft_id`. The endpoint creates a reversing `amendment` (action `reverse`) and confirms it at once. The original stays on record, and the activity feed then shows it with `reversed: true` next to a `correction/amendment` item.

- The workspace comes from the path, so no `X-Workspace-Id` header is needed. The request needs the `X-CSRF-Token` header like every POST, plus `Idempotency-Key: <8–150 chars>`.
- The body is optional: `{"reason": "Entered twice"}`, 3–500 chars. The default reason is "Undo from the recorded entries".
- It requires the same capability as a manual correction (`amend_finalised`: owner and trusted).
- Response 200:

```json
{
  "receipt": {"id": "uuid", "short_ref": "R-0012", "draft_id": "uuid", "kind": "amendment",
              "business_event_id": "uuid", "summary": "…", "created_at": "…Z", "result": {}},
  "draft": {"id": "uuid", "kind": "amendment", "status": "committed", "receipt": {}},
  "undone": {"draft_id": "uuid", "receipt_id": "uuid", "receipt_ref": "R-0007", "kind": "sale",
             "business_event_id": "uuid"},
  "replayed": false
}
```

- Retrying with the same `Idempotency-Key` returns the same reversal receipt with `replayed: true` and posts nothing.
- Errors use the standard envelope:
  - 422 `validation_failed`: the `Idempotency-Key` header is missing or malformed, or the `reason` is bad.
  - 404 `not_found`: no recorded entry with that draft id in this business. This also covers another business's id.
  - 403 `forbidden`: the user lacks `amend_finalised`.
  - 409 `already_amended`: the entry was already undone or corrected.
  - 409 `reversal_blocked`: later dependent entries exist (e.g. a collection allocated to the sale) or the lot is closed. `details.problems` lists the reasons.
  - 409 `day_closed`: today's business day is already closed. No correction draft is left behind.
  - 422 `validation_failed` with `details.fields.target_id`: the record type cannot be corrected. This includes an undo itself, party creation, lot carry/close and day close.
