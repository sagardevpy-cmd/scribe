# Environment, Docker and deployment contract

## Hackathon startup

The latest supplied pack requires a public original-code repository, root docker-compose.yml, a fixed exposed app port, .env.example with no secrets, and a main screen that starts without .env or provider keys.
This plan selects localhost:8000; bind 0.0.0.0:8000 inside the application image. Use same-origin frontend/API. A later explicit dashboard port requirement overrides this planning choice.
The default documented command should be docker compose up --build. Do not make a missing env_file a mandatory dependency. Use optional/default variable interpolation supported by the pinned Compose contract.
Build static frontend in a Node stage, install pinned Python/runtime/media/PDF/font dependencies and run as non-root. Keep a separate worker service from the same image and PostgreSQL with durable volume.
Run migrations through a well-defined startup/init command with ordering/locking, not races in every replica. Health checks distinguish readiness/dependencies from process liveness.
Provide persistent shared local artifacts for API/worker. Do not expose Postgres publicly by default or bake .env/secrets into image layers/context.
README documents development, test, clean-start, stop and data-reset commands. Data deletion is explicit; never include docker compose down -v in a routine verification command against a user's real database.

## Mode separation

| Mode | Identity/data | Providers/storage |
|---|---|---|
| No-key reviewer | Fictional isolated session/workspace; visible sample badges | Deterministic input fixtures; shared validation/domain posting; local artifacts |
| Configured local | Verified real login; separately selected business | Real SMS/STT/model/Meta where enabled; local or test DB/artifacts |
| Hosted | Production authentication, explicit privacy/retention policy | Neon, private R2, Cloudflare runtime/queues, server-side secrets |

Missing providers show actionable unavailable status and never grant a sample bypass into real records. Never label typed sample output as real speech.
Do not prefill real charge defaults from fixtures. The no-key route must not accept real customer data under an implied verified production account.

## Environment catalogue

Claude creates .env.example with placeholders, comments, mode/requirement notes and safe local defaults. Concrete variable names may be refined consistently across code/runbook/CI.

| Variable group | Suggested names | Rule |
|---|---|---|
| App | APP_ENV, APP_BASE_URL, APP_SECRET, DEMO_MODE | Production secret required before real sessions; demo isolated |
| Domain DB | DATABASE_URL, DATABASE_MIGRATION_URL | Runtime least privilege, separate migration role; SSL in hosted use |
| ADK DB | ADK_SESSION_DATABASE_URL, ADK_DATABASE_MIGRATION_URL | Explicit schema and migration owner; scoped sessions |
| Artifacts | ARTIFACT_BACKEND, ARTIFACT_ROOT | local or r2, private access |
| R2 | R2_ACCOUNT_ID, R2_ENDPOINT_URL, R2_BUCKET, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY | Server only; private bucket/least privilege |
| SMS | SMS_OTP_PROVIDER, OTP_HMAC_SECRET and selected provider fields | No universal production OTP; secret digest, limits/expiry |
| Speech | SARVAM_API_KEY, SARVAM_STT_MODEL | Verify candidate saaras:v4 and REST limits |
| Model | GEMINI_API_KEY, GEMINI_MODEL | Verify available model + compatible ADK structured tools |
| WhatsApp | WHATSAPP_ACCESS_TOKEN, WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_BUSINESS_ACCOUNT_ID, WHATSAPP_APP_SECRET, WHATSAPP_VERIFY_TOKEN, WHATSAPP_GRAPH_VERSION | Server only; verify API version and asset identity |
| Optional TTS | ENABLE_TTS and pinned provider/model/language config | Disabled until separate validation |
| Cloudflare deploy | CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN and bindings | Deployment environment only, scoped account access |
| Durable edge/internal | Queue/DLQ/binding names, INTERNAL_WORKER_SECRET, scheduler controls | Internal authentication; no public triggering of privileged work |
| Operational | Request/audio limits, retry/usage caps, retention/expiry policy | Safe bounded choices documented |

Only deliberately public values may have VITE_ prefix. Never expose provider keys or database URLs in a frontend bundle.
Ignore .env, .env.*, local credentials, databases, raw private recordings, tokens and signed URLs, while explicitly retaining .env.example. Ensure test config remains safely tracked without secrets.
Do not print whole environments or credential files. Provider errors/logs must redact sensitive headers/URLs.

## Cloudflare architecture

Verify current Containers availability, Workers Paid/account limits and actual deployment API before choosing syntax.
Use a small Worker/Durable Object controller to start/proxy the Python container and serve/rout static assets. Business logic remains Python.
For webhook intake validate original Meta signature/expected account, persist bounded raw source privately in R2 and durably enqueue its reference. ACK only after required storage/queue acceptance; partial failures must be retry-safe.
Queue consumer invokes a finite authenticated processing command/endpoint. Jobs/checkpoints live in Neon. Queue/scheduler/alarms resume pending retries and outbox work after container shutdown; no always-on hosted polling assumption.
Do not acknowledge queue completion merely because a container was started; ensure durable checkpoint/effect semantics and retry-safe redelivery.
Keep container-local files temporary. Never use them for authoritative ledger, sessions, media or PDFs.
Document separate migration/provisioning/deployment steps, necessary bindings, egress and actual native dependency/architecture compatibility.

## Neon

Use SSL/TLS, separate migration/runtime identities and non-BYPASSRLS runtime privileges. Verify RLS with actual application connections.
Use transaction-local scope; session settings must not leak through pools. Choose a pooled/direct connection strategy compatible with ADK sessions and transaction behavior. Migration ownership and advisory locks must work on the chosen endpoint.
Preserve durable jobs, outbox, conversation/source evidence, ADK session state, journals and document metadata. Test reconnect, restart and restoration against the actual database behavior.

## R2

Buckets stay private. Generate server IDs, verify ownership/content bounds and store SHA-256 metadata. Expiring media/document access requires current authorization or deliberately scoped short-lived delivery capability.
Audit CORS only for flows requiring direct browser access; prefer authenticated application downloads where practical.
Use lifecycle/retention rules only after the owner policy is decided. Preserve document revisions/required evidence and prove restoration/access after restart.

## Release operations

Deploy exact committed source/image; record SHA/image identifier and configuration version without secrets. Run migrations, health checks and hosted E2E/smoke tests.
Rollback application image only when schema compatibility is proven. Otherwise use documented roll-forward/recovery. Destructive migrations require concrete backup/impact review.
Back up DB plus artifact manifest/versions, restore to isolated resources and reconcile before claiming recovery.
Provisioning a paid plan, selecting real retention/deletion policy and unavailable account access are explicit owner decisions; do not invent approval or silently activate charges.
