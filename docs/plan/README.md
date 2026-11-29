# TradeScribe delivery plan

Status: implementation has not started. The repository has a bootstrap commit and the required feature branch.

There are exactly five slices:

| Slice | User-visible outcome | Specification |
|---|---|---|
| 1 | A verified owner sets up a private business, parties and confirmed lot arrivals | 01-foundation.md |
| 2 | Real speech becomes an editable, explicitly confirmed sale with connected stock and dues | 02-voice-sales.md |
| 3 | Payments, brokerage accounting, settlements and canonical pattis reconcile | 03-accounting-documents.md |
| 4 | Complete daily work continues across web/WhatsApp, staff, offline retries and amendments | 04-channels-day-close.md |
| 5 | A tested, reproducible build is deployed and its evidence is documented | 05-release-deployment.md |

Each slice includes UI, backend, migrations, tests, documentation and operational effects. Automated testing and deployment preparation begin in slice 1; slice 5 performs the complete release gate.

The supplied design text is preserved in ../reference/design-baseline.txt. Its eleven visual architecture/workflow diagrams are supplied separately as editable Mermaid in ../reference/architecture-diagrams.md; text extraction alone does not preserve those visuals. Source implementation status was pending. Do not import example rates into a real business or treat targets as measured performance.

REVIEW.md records the scope/contract audit and repairs. source-acceptance.csv maps 99 explicit source cases plus the golden fixture to slices and planned checks; all remain NOT_RUN.

Use claude-execution-prompt.md as the implementation kickoff. STATUS.md is the resumable progress record. coordination.md defines task and report handoffs, including how to proceed without waiting for another external planning response.

The plan fixes localhost port 8000 as an implementation choice because the supplied hackathon contract requires a fixed exposed port but does not prescribe a number. Record any later explicit dashboard instruction before changing it.

Deliverables include working application code and tests, Dockerfile, docker-compose.yml, .dockerignore, .env.example, pinned lockfiles, migrations, CI, provider/deployment adapters, backup/restore scripts, release evidence and a concise runbook. The separate pitch PDF and video are submission artifacts; a live deployment alone does not submit the hackathon entry.
