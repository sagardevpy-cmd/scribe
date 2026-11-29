# Implementation kickoff

You are the primary implementation agent for TradeScribe. Read CLAUDE.md, docs/plan/README.md, the implementation plan, contracts, acceptance matrix, environment contract and original reference baseline. Work only within the repository, integrating on feat-scribe-system.

The user requests complete development, rigorous end-to-end testing, commits and deployment, with one frontend/backend repository and exactly five slices. Use normal development without OpenSpec. Use multiple sub-agents with bounded file ownership and explicit integration contracts.

First inspect the existing branch/work, refine the plan into concrete tasks and record the task allocation in STATUS.md. Resolve routine technical details yourself, verify current provider/SDK/API contracts and pin compatible versions. Do not treat source example model versions as a substitute for an integration smoke test.
Read REVIEW.md, source-acceptance.csv and the editable source diagrams. Preserve all 100 planned source scenarios, including required owner merge, F-10 return, WEB-17 capture cleanup and WEB-18 accessibility. Use the clarified opening/excess-credit, payment-concurrency and web-versus-webhook acknowledgement contracts before assigning parallel tasks.
Commit the planning baseline on the feature branch after reviewing it; this is separate from claiming application implementation.

Execute slices 1–5 in order. For each:
1. Plan the user journey, contracts, migrations and independent test expectations.
2. Assign bounded backend/domain, frontend and QA/infrastructure tasks to sub-agents; parallelize safe independent tasks after contracts are agreed.
3. Build a working UI -> API -> PostgreSQL path and integrate changes.
4. Run the relevant automated/domain/PostgreSQL/browser/Docker checks, inspect failures and fix them.
5. Record exact results and remaining external gates in docs/evidence/slice-N.md and STATUS.md.
6. Commit the verified milestone and proceed without asking the user to approve routine progression.

Use Python FastAPI, Python Google ADK, Sarvam, Gemini, PostgreSQL, React/Vite/Tailwind, durable jobs/outbox and native-script PDFs. Production is Cloudflare Containers plus Neon and private R2. Local Compose has app/API, worker and PostgreSQL; default startup exposes localhost:8000 with no .env/keys.

The core invariant is preview -> explicit current-revision confirmation -> one atomic economic posting. Enforce tenant isolation, permission rechecks, exact arithmetic, stock locks, balanced journals, idempotency and preserved history from the beginning.
Complete the full source scope and web/WhatsApp parity. Golden fixture is ₹13,220 gross, ₹793 fee, ₹200 labour, ₹2,000 advance recovery and ₹10,227 net; Salim due ₹10,580 after his sale, ₹5,580 after his ₹5,000 collection.
Do not reduce scope silently to a visual prototype or replace real-provider tests with sample buttons.

When credentials/account capability, authorized budget, consented recordings or live recipients are missing, ask for the exact inputs once and continue independent work. Keep mocks/samples/live evidence distinct and never fabricate a passing result. The release stays incomplete if a required live gate remains blocked.
Do not change global config/permission rules, bypass rejections, force-push, merge main, commit secrets or add automated authorship/co-author credits.

Finish by running the full release gate and fresh no-env Docker startup, reconciling golden/security/concurrency results, restoring a backup, deploying the exact committed source when authorized access exists, verifying hosted smoke tests and pushing feat-scribe-system.
Final report must name commit SHA, actual commands/results, deployed URL, evidence paths, blocked live cases and operational limits. Do not stop at a plan or a partial slice when independent authorised work remains.
