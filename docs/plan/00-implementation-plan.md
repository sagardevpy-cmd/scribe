# Implementation plan

## Product and release boundary

TradeScribe serves mandi commission agents, owners with munims and independent brokers. Farmers/buyers are party records, not app accounts. A verified user can complete the entire trading day in the mobile web app without linking WhatsApp. One service-side Cloud API number optionally connects each user's existing WhatsApp identity to the same scoped application workflows.

The release covers business setup, permission presets/invites, party ambiguity, lots and explicit quantities/units, cash/credit sales, both settlement modes, commissions for farmer/buyer/both, labour/transport, advances, receipts/payouts, lot/daily pattis, stock carry/return, owner day-close, authorised amendments, reports, evidence, reminders, browser recovery and channel parity.

Optional TTS, optional farmer delivery and optional thermal printing must not displace the reliable core. If TTS/delivery is enabled, implement and verify its specified protections. Browser/PDF printing is required. Broad integrations and user pricing are outside scope.

## Scope and precedence guard

Explicit user decisions take precedence over the supplied baseline; the baseline takes precedence over routine planning defaults. DECISIONS.md records the selected Cloudflare/Neon/R2 route and fixed local port choice. Reference diagrams/text remain historical source material where they still list hosting candidates; environment-deployment.md is the selected deployment contract.

WhatsApp is optional for each customer's use, not optional implementation scope: the shared adapter, linking, parity and configured live tests remain required. Missing Meta credentials block the live gate rather than remove the feature. Owner-reviewed duplicate merge is required by I-10. Requested optional farmer delivery must obey D-05 destination/window/permission checks, and its UI/adapter must have an honest unconfigured state. Optional TTS may remain disabled with a recorded reason and its live gates marked not enabled, never passed. Thermal printing/PWA installation stay optional. No new pricing, auction, resale or bank-transfer workflow is introduced.

Separate application readiness from submission readiness. The source requires a pitch PDF and <=3-minute video for submission; prepare the deliverables/checks, while owner publication/submission and unavailable real recipients/recordings remain explicit external gates. Do not silently treat those external gates as completed application tests.

## Repository shape

Use a layout such as:

- frontend/: React/Vite/Tailwind mobile app, typed API client, browser tests.
- backend/app/: FastAPI composition, identity, ingress, parties, lots, drafts, accounting, conversations, adk_runtime, documents, delivery and operations.
- backend/migrations/: application migrations with explicit ownership.
- backend/tests/: domain, PostgreSQL integration, security and provider-contract tests.
- infra/cloudflare/: Worker/Durable Object/Queues/R2 integration and deployment configuration.
- scripts/: development, verification, deployment and backup/restore commands.
- tests/e2e/: full browser and cross-channel scenarios if not under frontend/.
- docs/: plan, architecture decisions, provider setup, operations and redacted evidence.
- Root: Dockerfile, docker-compose.yml, .dockerignore, .env.example, README.md and CI configuration.

Claude may refine directory names while retaining one repository and all boundaries. Keep business logic in Python. TypeScript infrastructure code manages routing/durable handoff, not a second accounting implementation.

## Runtime and data

A modular monolith is the deployment unit. Compile frontend assets and serve them from the API/reverse-proxy path on one origin. Run a separate local worker process from the same image.
Use SQLAlchemy/Alembic or compatible explicit migration tooling, PostgreSQL, an async driver compatible with the pinned ADK release, a PostgreSQL-backed durable queue and an outbox.
ADK DatabaseSessionService persists under separately managed schema/migrations. It augments canonical conversation/workflow records; it never becomes the financial source of truth.

Private artifacts use a local shared volume in Compose and R2 in production. Include hash, workspace ownership, source ID, size/type and version metadata. Access is authenticated/short-lived; public buckets are forbidden.

## Slice sequence and dependencies

1 -> 2 -> 3 -> 4 -> 5 is the integration order. Within a slice, parallelize only tasks with agreed contracts and independent files. Start CI, hosted-runtime smoke work, credential collection and test fixtures early.
A slice is complete only when its UI reaches its backend, persistence survives restart, its tests pass and its evidence/status are updated.
A slice may be locally verified with external checks blocked, but the release cannot be called fully verified until all required live gates pass.

## Planning refinement before coding

Inspect existing work and branch. Create a concrete task list mapping every source requirement to an implementation module, numbered slice and acceptance test.
Use source-acceptance.csv as the enumerated baseline: preserve all 99 explicit source IDs and golden alias F-01, including F-10, I-10, WEB-17 and WEB-18. Replace planned check references with actual tests/evidence as implemented; no case starts as passed.
Verify SDK/model availability, select an SMS adapter with the user, pin dependencies, and settle migration ownership. Define request/response schemas and error conventions before parallel work.
Create the smallest full path in slice 1: isolated reviewer screen -> confirmed party -> confirmed arrival -> durable stock read. Add real phone OTP once configured without changing domain services.
Do not postpone tenant isolation, idempotency, exact arithmetic or balanced journals until the final slice.

## Shared service path

Channel ingress -> authenticated actor/business -> durable source/job -> STT if audio -> scoped ADK turn -> deterministic resolution/validation -> persisted draft revision -> preview -> explicit confirmation controller -> atomic posting -> outbox -> receipt/documents.

Text, forms, web speech and WhatsApp all converge on this service path. Forms may collect structured values directly but cannot bypass proposal validation or confirmation.

## Release gates

- Root Compose works with no .env/provider secrets and exposes http://localhost:8000.
- All applicable source acceptance cases have named tests; baseline financial results reconcile.
- Non-bypass application role demonstrates isolation under PostgreSQL RLS and connection reuse.
- Browser journeys, real Sarvam/Gemini/ADK, live SMS, actual microphone and required WhatsApp parity are verified separately.
- Worker failure/replay, restore and hosted restart are exercised.
- Cloudflare deployment runs the committed image/source with private R2 and Neon; deployed smoke tests pass.
- No unresolved critical/high defects or unlabelled test gaps. Record any remaining external blocker and do not declare full completion.
- Final report gives branch, commit, commands/results, deployment URL, fixtures, live-test evidence, costs/access limitations and next operational steps.
