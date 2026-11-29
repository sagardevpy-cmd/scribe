# Slice 5 — Rigorous release verification and hosted deployment

## User outcome

A fresh checkout starts without credentials; the complete configured application works over public HTTPS on Cloudflare Containers with Neon and private R2. Tests, recovery procedures, release provenance and remaining limits are inspectable.

## Included work

Complete CI and one documented verification entry point. Pin dependencies and commit lockfiles. Run lint/type checks, domain tests, PostgreSQL integration/security/concurrency tests, actual built-app browser E2E, provider contracts, Docker clean-start and the complete source acceptance catalogue.
Build the image for the architecture supported by the actual Cloudflare account/runtime; do not assume an Apple Silicon local image is deployable unchanged. Verify native FFmpeg/PDF/font dependencies inside the image.
Keep no-key local startup and real hosted operation explicitly configured, without production sample bypasses.

Implement Cloudflare Worker/Durable Object controller and durable queue/scheduler adapters compatible with current official APIs. Keep business/ADK/media logic in Python container.
The webhook edge validates raw signature and stores private raw source/queue references durably before success. A bounded consumer invokes/resumes Python processing and only acknowledges queue work after durable stage/effect checkpoint; retries have stable identities.
Do not rely on an infinite hosted polling process, local filesystem, in-process background task or a successful HTTP response as proof of durable completion. Scheduler/queue events resume retry/outbox work; R2/Neon own durable data.
Protect internal worker endpoints with service-only authentication not exposed to browser clients. Preserve verified ingress identity; never trust a user-forged routing header.
Use migration credentials separately from the least-privilege runtime role. Apply domain and ADK migrations with explicit ownership/order and verify RLS after deployment. Avoid a startup migration race across replicas.
Keep R2 buckets private; short-lived URLs, hashed artifacts, real access tests and compatible CORS/HTTPS microphone behavior.

Create redacted structured logs with correlation IDs, stage timing, retry counts, queue age, outbox status and reconciliation metrics. Exclude OTPs, access keys, signed URLs and private business payloads from public logs.
Add bounded retention/consent/deletion policy, usage caps and restart-safe cleanup. Do not advertise indefinite original-audio retention. Obtain a concrete owner choice for unresolved production retention, and do not silently enable deletion.
Implement backup/restore for authoritative PostgreSQL plus artifact manifests/versions. Restore into an isolated environment and compare journals, quantities, source links and accessible document revisions. A volume existing or a backup command exiting zero is insufficient proof.
Document deployment, secrets setup, migrations, rollback/roll-forward, recovery, account requirements and operational limits.

## Live and language gates

Verify real SMS login, real web microphone, real Sarvam transcription, real Gemini-backed ADK, session persistence, real linked WhatsApp and ordinary authorised recipient flow.
For Hindi/Hinglish, Telugu, Tamil, Marathi, Punjabi and Bengali, collect consented actual-speaker audio in clean and representative noisy conditions, including numbers, fractional weights, names/scripts, paraphrases and correction turns.
Record sample counts and expected/observed fields, first-pass errors, residual errors after confirmation, latency and PDF/reply readability. Provider language support and generated audio are not actual-speaker evidence.
Optional TTS has a separate numeric-pronunciation/language gate. Leave it disabled rather than claim an unverified result.

## Required release drills

- Fresh clone/build with .env absent and provider variables unset -> main screen at fixed port, labelled samples, no real-record bypass.
- Concurrent stock/confirmation load; exact reconciliation and one-effect retries.
- Crash after durable intake, after STT, after draft and immediately after commit; queue redelivery resumes safely.
- Provider quota exhaustion/timeout, uncertain outbound send and revoked authority.
- Container termination/restart, database reconnect and connection-pool isolation.
- Actual backup restoration and private artifact access.
- Hosted cold start webhook ACK durability, finite job retries and native dependency checks.
- Browser microphone over public HTTPS, real supported mobile/desktop browsers and 360px layout.

Performance goals are measurements to attempt, not invented pass thresholds: durable webhook ACK p95 <1s, typical preview p50 <=4s/p95 <=10s, financial posting p95 <1s excluding external delivery. The source also proposes hosted recovery objectives RPO <=15 minutes and RTO <=60 minutes; report measured results only after a real restore drill, without promising those objectives in advance. Record sample sizes, warm/cold conditions and failures. Never optimize by dropping durability or confirmation.

## Suggested parallel assignments

Primary owns final integration/deploy/credential handling and commit provenance.
QA agent audits the requirement matrix and runs complete E2E/regression against real PostgreSQL.
Infrastructure agent finishes deployment/recovery/CI adapters and drills within assigned files.
UX/language agent verifies mobile/accessibility/native-script output and records actual evidence.
Sub-agents cannot mark another agent's unrun tests passed. The primary reproduces critical accounting/security/release checks.

## Submission preparation

Prepare README, reproducible commands, a <=3-minute demo script and fixture reset. The supplied rules also require a separate text-readable pitch PDF <=30 pages and <=10 MB, and a public/unlisted YouTube video <=3 minutes.
Prepare the separate pitch PDF and demo script as release deliverables, checking the PDF's text readability, page count and byte size. Prepare a <=3-minute demo recording when the environment and permissions support capture; otherwise record the exact external completion step. YouTube publication/hackathon submission require the owner's authorized destination/action and are separate submission gates; do not describe them as completed merely because application deployment passes. Use fictional data and accurate dependency-cost/availability statements. Live link must represent repository source.
User pricing/billing stays excluded. Verify public provider rates before writing numeric cost claims.

## Final gate and report

Run the documented suite after final integration, commit the verified result and push feat-scribe-system. Deploy that exact committed source/image, record its SHA/image provenance and run hosted smoke tests.
Do not merge main automatically. Do not commit secrets/private artifacts.
Report actual commands and results, test categories/counts, golden reconciliation, live-provider/language evidence, deployed URL/health, DB migration/restore proof, known defects and unresolved external gates.
If required credentials, real recordings, account capability or budget are missing, mark the precise gate blocked and keep the release status incomplete. Supply the deployable tested code/runbook; never rename a blocked gate as a pass.
