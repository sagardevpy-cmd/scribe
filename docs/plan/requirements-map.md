# Source coverage and slice ownership

This map supplements the supplied reference text and eleven editable diagrams. source-acceptance.csv enumerates every explicit source case, rather than relying only on these grouped rows.

| Source area | Slice owner | Coverage |
|---|---|---|
| PRD 1–5: purpose, people, channels, setup | 1,4 | Business types, independent web, OTP, invitations, optional channel link |
| PRD 6: party identity | 1,4 | Stable scoped refs, names/aliases/collisions, confirmed create, reviewed merge |
| PRD 7: arrival | 1,3 | Quantity/unit, separate deliveries, explicit charges and advance context |
| PRD 8–9: sale and incomplete/change instructions | 2 | Clarification, revisions, explicit target/confirmation, repeat notes and limits |
| PRD 10: money | 3 | Separate fees, labour/transport, FIFO editable allocation, advances/payouts/openings |
| PRD 11–12: pattis, brokerage | 3,4 | Canonical lot/daily statements, closure and full/fee-only distinction |
| PRD 13–14: day/records/language/evidence | 3–5 | Carry/return, owner close, correction history, scripts and evidence |
| PRD 15–18: acceptance, policies, launch, parity | 1–5 | All named cases; source web-parity matrix and real gates |
| HLD components/lifecycle/security | 1,2,4 | Shared services, durable ingress, drafts, atomic posting, RLS and outbox |
| HLD ADK/hosting/web continuity | 2,4,5 | Persistent scoped sessions, finite hosted jobs, complete web and offline recovery |
| LLD schemas/state/permissions | 1–4 | Explicit migrations/constraints, transitions and final authority check |
| LLD arithmetic/posting/corrections | 2–4 | Exact values, cumulative deltas, balanced journals and preserved history |
| LLD jobs/evidence/validation | 2–5 | Stage leases/retries, canonical snapshots, isolated restore and private artifacts |
| Provider runbook | 2,4,5 | Sarvam/Gemini/SMS/Meta setup, exact current versions and ordinary recipient tests |
| Acceptance F/I/C/D/R/POL/WEB/ADK/HOST | 1–5 | Named automated/manual evidence mapped before release |
| Business/hackathon plan | 5 | Public original-code repo, startup contract, honest costs/evidence, pitch/video constraints |

Claude must inspect the full reference for details not duplicated in a slice. If a requirement is absent from the implemented task map, assign it before claiming completeness. Do not silently discard lower-visibility requirements during final testing.
