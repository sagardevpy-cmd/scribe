# TradeScribe implementation contract

## Mission

Build and test the complete TradeScribe application described in docs/reference/design-baseline.txt, following the five slices in docs/plan. This is normal development; do not install or introduce OpenSpec. The primary implementation agent must refine the plan into concrete tasks, use multiple sub-agents, integrate their work, fix failures, commit verified milestones and deploy when the required account access is available.

Repository: https://github.com/sagardevpy-cmd/scribe
Local project: /Users/sagar/scribe
Development branch: feat-scribe-system
Project owner: Team Dhwani
Commit identity: use the repository's existing local Git settings.

## Read order

1. docs/plan/README.md
2. docs/plan/00-implementation-plan.md
3. docs/plan/api-data-contracts.md
4. docs/plan/acceptance-matrix.md
5. docs/plan/environment-deployment.md and docs/plan/CREDENTIALS.md
6. docs/plan/coordination.md and docs/plan/STATUS.md
7. docs/reference/design-baseline.txt, docs/reference/architecture-diagrams.md, docs/plan/REVIEW.md, docs/plan/source-acceptance.csv and the current numbered slice.

The reference is the complete text extraction of the supplied 57-page design baseline, not evidence of an implemented system. Explicit user decisions override source defaults. Record routine technical decisions in docs/plan/DECISIONS.md and continue. Ask only for missing credentials, consequential account/budget choices or genuinely ambiguous product behavior.

## Fixed choices

- One repository: React/Vite/Tailwind frontend, Python FastAPI backend, Python Google ADK, PostgreSQL, durable jobs/outbox, bounded FFmpeg processing and a native-script-capable PDF renderer.
- Sarvam Saaras speech-to-text and Gemini interpretation. Pin actual compatible package/model/API versions after a smoke test. Do not assume a model string in the reference is still accessible.
- Production: Cloudflare Containers for Python, Worker/Durable Object infrastructure glue, Neon PostgreSQL, private R2 artifacts, durable queue/scheduler triggers. Local: app/API image, worker using that image, PostgreSQL and a shared private artifact volume.
- Complete web product. WhatsApp is an optional channel for users, with shared business services and full web parity.
- Phone SMS OTP establishes web identity independently of WhatsApp. Samples are isolated and labelled; no sample OTP can access real records.
- No user subscriptions, checkout, procurement/resale, auctions or automatic bank transfers.
- Exactly five slices. Finish integration and checks per slice; do not deliver disconnected frontend/backend layers.

## Non-negotiable invariants

Financial state changes only after an explicit confirmation of the current persisted draft revision, canonical preview hash and unexpired 30-minute validity window. Recheck current membership, authority, stock, day state and economic outcome in one database transaction. Serialize with closure/revocation and competing allocations, advances and payables as well as stock. A changed outcome requires a fresh preview. Duplicate confirmation has one economic effect and returns the same canonical receipt.

Use integer paise for money and exact decimal quantities/rates. Business days use Asia/Kolkata; timestamps persist in UTC. No guessed crate-to-kg conversions. Percentage charges use the agreed cumulative rounding policy and post deltas. Cash sale and receipt are atomic. Fee-only brokerage records fees, never the produce principal as broker money.

Scope every domain query, proposal, conversation, artifact and posting. PostgreSQL RLS must use a non-superuser/non-BYPASSRLS runtime role and transaction-local scope. Composite foreign keys prevent cross-business references. Never trust model-supplied actor/workspace IDs.

Keep immutable events, journals, quantities, allocations, evidence, document versions and closure snapshots. Rendering/reprinting a statement cannot post a payment or recover an advance. Closed-period corrections preserve originals and label effective/posting dates.

Durably accept work before acknowledging it. Jobs and outbox survive restarts and retries. Provider timeouts cannot invent values or financial success. Hosted compute can stop; durable state stays in Neon/R2, not the container filesystem.

## Delivery behavior

Use bounded sub-agent tasks with file ownership. Integrate and run relevant tests yourself. Keep a requirement-to-test mapping. Fix causes of failed checks; do not weaken assertions to get a green run.
Run browser tests against the actual built application and PostgreSQL. Test Docker startup from a fresh environment with no .env. Keep mocks, synthetic fixtures and real integrations explicitly labelled.
Keep secrets server-side and ignored. Do not disable sandbox/approval checks or edit personal/global permission rules.
Do not add automated authorship credits to documents or commits.
Commit meaningful verified milestones on feat-scribe-system. After each slice passes, open a PR to main and merge it (D29), then continue on feat-scribe-system synced with main. Never force-push.
Continue through all five slices without requiring a user message between slices. Missing external credentials block affected live checks only; keep building and testing independent work. Report the exact missing fields once, never fabricate a passing result.
