# Decision log

| ID | Decision | Basis |
|---|---|---|
| D01 | Frontend and backend share sagardevpy-cmd/scribe | User instruction |
| D02 | Development integrates on feat-scribe-system before application work | User instruction |
| D03 | Exactly five end-to-end slices; primary uses multiple sub-agents | User instruction |
| D04 | Normal development without OpenSpec | User instruction |
| D05 | Python FastAPI and Python Google ADK; React/Vite/Tailwind | Supplied design |
| D06 | Sarvam STT and Gemini interpretation | User instruction and supplied design |
| D07 | Neon PostgreSQL and private R2 artifacts | User instruction |
| D08 | Cloudflare Containers runtime with durable edge orchestration | User selected in clarification |
| D09 | Attached pack contains current hackathon rules | User confirmed in clarification |
| D10 | Complete web workflow independent of WhatsApp | Supplied design |
| D11 | Phone SMS OTP; optional separately proven WhatsApp identity link | Supplied design |
| D12 | Separate fees for farmer and buyer when both pay | Confirmed source policy |
| D13 | Default collection allocation is oldest eligible debt first, editable in preview | Confirmed source policy |
| D14 | Recover advances only up to positive available proceeds; carry remainder | Confirmed source policy |
| D15 | Draft revision validity is 30 minutes; expire without deleting content | Confirmed source policy |
| D16 | Short voice notes up to 30 seconds; maximum 10 instructions; never silently truncate/partially post | Confirmed source policy |
| D17 | Integer paise; exact decimals; Asia/Kolkata business days | Confirmed source policy |
| D18 | No implicit crate/bag weight conversion | Confirmed source policy |
| D19 | Trusted munim amendment notifies owner; close-day remains owner-only | Confirmed source policy |
| D20 | Farmer phone optional; explicit charge choice including zero | Confirmed source policy |
| D21 | Local fixed app port 8000, bound to 0.0.0.0 inside image | Planning choice; source requires fixed port but names no number |
| D22 | No automatic AI authorship/co-author credits | User instruction |
| D23 | Source model strings are candidates; verify availability and pin a compatible release | Source integration rule |
| D24 | API money uses explicitly named paise integer strings; rates/quantities use exact decimal strings | Technical contract clarification; ledger still stores integer paise |
| D25 | Opening entries use a balancing control; unallocated receipt excess uses a party-credit liability | Technical posting clarification of existing opening/excess-credit policy; no new income/cash event |
| D26 | Required duplicate merge, all 18 WEB cases and F-10 remain in scope | Source I-10, WEB-01…18 and F-10; repairs conditional/count wording |
| D27 | Web confirmation responds saved after commit; webhook success acknowledges durable intake before asynchronous shared posting | Clarifies channel transport timing while retaining one domain controller |
| D28 | Line gross rounds once to paise using ROUND_HALF_UP; cumulative commission still follows the source's separate whole-INR rule | Labelled technical default for an unspecified line-rounding detail; snapshot policy |
| D29 | After each slice passes, open a PR from feat-scribe-system to main and merge it; then continue on feat-scribe-system synced with main. Supersedes the plan's "never merge main" rule | User instruction, 2026-11-29 |
| D30 | SMS OTP uses Twilio Verify on trial credit (free; trial sends only to verified numbers). A `log` adapter writes codes to the server log only when APP_ENV is not production and SMS_OTP_PROVIDER=log; unset provider means login unavailable, never a universal code | User asked for the free option, 2026-11-29 |
| D31 | Authorised paid spend is zero. Cloudflare Containers requires Workers Paid, so hosted Python on Containers is blocked; the free hosting route is re-decided with the user before slice 5. Neon free tier for hosted Postgres; R2 free tier only if it activates without charges | User instruction, 2026-11-29 |
| D32 | Backend follows pragmatic Clean Architecture per module: domain (pure) / application (use cases + Protocol ports) / infrastructure (SQLAlchemy UoW, provider adapters) / api (thin routers), composition root wiring; DB-level guarantees (RLS, locks, deferred journal check) stay in PostgreSQL. Status: slice 1 backend shipped in its feature layout (restructure not started before the deadline); new slice 2–4 code uses ports for providers; import-linter not yet enforced | User approved, 2026-11-29 |
| D33 | Neon project wild-waterfall-79026960 (us-east-2, PostgreSQL 18.7): database `scribe` owned by `scribe_owner` (migrations); runtime `scribe_app` is NOSUPERUSER/NOBYPASSRLS; `neondb_owner` (BYPASSRLS) is never used by the app. Direct endpoint used because the pooler hostname does not resolve. Hosted URLs live in .env as NEON_DATABASE_URL / NEON_DATABASE_MIGRATION_URL, not DATABASE_URL, so local Compose keeps its own database. `neon init/deploy` (neon.ts, npm agent tooling) not adopted for this Python app. Local Postgres to be aligned to 18 at slice 1 integration | User supplied Neon, 2026-11-29 |
| D34 | Optional farmer document delivery: `POST /api/documents/{id}/delivery-drafts` with confirmed destination, queued via the WhatsApp outbox only; without Meta credentials the draft is created blocked with `blocked_reason: not_configured` and confirm returns 409 (honest unconfigured state, nothing queued). Optional TTS read-out stays disabled (ENABLE_TTS unset); its live gates are recorded as not enabled, never passed | Source D-05 and optional-TTS rule, 2026-11-29 |
| D35 | Free hosting route: Render free web service (Docker) + Neon. Because Render free has no background worker and an ephemeral disk: the durable job worker runs inside the web process when RUN_WORKER_IN_PROCESS=true (jobs live in Neon and resume after spin-down), and private artifacts use ARTIFACT_BACKEND=postgres (bytea in Neon, size-bounded, workspace-scoped with RLS) until R2 is approved. Local Compose keeps the separate worker and local volume | Zero paid spend (D31); user asked for free option, 2026-11-29 |
| D36 | Party merge (I-10) is refused while pending drafts still reference the source party (owner finishes or cancels them first) instead of auto-revalidating them; new drafts on a merged-away party are rejected with 422 party_merged. Safer than silent revalidation; previews stay explicit | Implementation choice within I-10, 2026-11-29 |
| D37 | WhatsApp uses Meta's test number with a long-lived (60-day) user access token obtained via fb_exchange_token from the API Setup token; a permanent System User token replaces it before any real launch. Token lives only in .env / deployment secrets | User asked for a longer-lived token, 2026-11-29 |
| D38 | Web sign-up and log-in use email + password (argon2-hashed, rate-limited, non-enumerating errors); phone SMS OTP is switched off (PHONE_OTP_ENABLED=false) because the Twilio trial cannot send to arbitrary numbers. Email is not verified yet (no email provider); staff invites are bound to the invited email. Supersedes D11/D30 for now | User decision, 2026-11-29 |
| D39 | WhatsApp channel is switched off (WHATSAPP_ENABLED=false): webhook and linking routes return 404, no outbound sends, all WhatsApp UI hidden, site says "coming soon". Code stays for re-enabling once the WhatsApp Business Account is available | User decision, 2026-11-29 |
| D40 | Voice-only product: every business record (parties, arrivals, sales, collections, payouts, advances, settlements, returns/carry, pattis, day close, corrections, owner party merge) starts from a voice note in the assistant. Manual entry forms are removed from the UI; screens are read-only views with a Speak action. Explicit Confirm/Cancel taps on each draft remain (core invariant). Exceptions: account/business setup, and a typed box inside the assistant only as the mic-unavailable fallback (same pipeline) | User decision, 2026-11-29 |

Append implementation decisions with date, alternatives considered when useful, consequence, verification and any user dependency.
No paid plan activation or expenditure limit has been supplied. Verify existing account access and ask for a concrete budget decision before activating paid resources.
| D41 | Auto-record voice entries (overrides the explicit-confirm invariant for voice): when a voice/typed note yields a complete, unambiguous draft, the server confirms it immediately through the same confirm controller (current revision + preview hash + deterministic idempotency key, all rechecks in one transaction), and the Speak screen shows what was recorded as a table. Incomplete or ambiguous notes get a follow-up question instead of a record. Mistakes are fixed by voice correction or an Undo action, both of which post a reversing amendment and keep the original. Owner party merge still needs one explicit tap because it cannot be reversed | User decision, 2026-11-30 |
| D42 | Agentic voice assistant: the model reasons over the full business context (settings, parties with balances, open lots, today's activity, this conversation's recent records) and plans multi-step work itself, calling tools in sequence and seeing each result (records are auto-recorded per D41 as the tool runs). It writes the reply in the user's language. Hard-coded intent routing and reply templates are reduced to safety nets. Guardrails stay server-side: tools resolve and validate every id and amount, all arithmetic goes through tools (ledger reads, settlement preview, an exact calculator), and a grounding check rejects any reply amount not present in tool results or the user's words, or any claim of a record that was not committed | User decision, 2026-11-30 |
