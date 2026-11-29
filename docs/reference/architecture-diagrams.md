# Supplied architecture diagram sources

Source: TradeScribe-C4-and-Architecture-Diagrams.md, version 1.3, 29 November 2026 (retained source-file version 1). These are the eleven editable diagrams corresponding to the visual appendix omitted by PDF text extraction.

The unmodified source below may say hosting remains open: ../plan/DECISIONS.md and ../plan/environment-deployment.md select Cloudflare Containers, Neon and private R2. Generic direct-API intake diagrams describe the local/API path; hosted Meta ingress must use the specified durable edge handoff. The shared sequence's queued confirmation and the web sequence's direct confirmation are adapter alternatives: web returns saved only after commit; webhook success means durable intake, followed by the same posting controller asynchronously. ../plan/api-data-contracts.md is the normative clarified contract.

---

# TradeScribe - C4 and Architecture Diagrams

Version 1.3 | Python + Google ADK | 29 November 2026

Eleven self-contained Mermaid diagrams. The complete web app and optional WhatsApp channel share business services, records, permissions and workflow revisions. Web login uses phone OTP. Hosting remains open between the documented candidates.

## C4 Level 1: System context

```mermaid
flowchart TB
  owner["Owner / agent - Runs own commission business"]
  munim["Invited munim - Records authorised business work"]
  broker["Independent broker - Full settlement or fees only"]
  app["TradeScribe - Shared voice bookkeeping engine"]
  sms["SMS OTP - Independent web sign-in"]
  farmer["Farmer recipient - Optional statement; no app account"]
  meta["Meta Cloud API - Individual WhatsApp conversations"]
  sarvam["Sarvam AI - Saaras STT / optional Bulbul TTS"]
  gemini["Gemini - Typed interpretation proposals"]
  owner -->|"Web or WhatsApp"| app
  munim -->|"Web or WhatsApp"| app
  broker -->|"Web or WhatsApp"| app
  app -->|"Login verification"| sms
  app -->|"Optional messages"| meta
  app -->|"Audio / text"| sarvam
  app -->|"Scoped context"| gemini
  app -->|"Via Meta, on request"| farmer
```

## C4 Level 2: Containers

```mermaid
flowchart TB
  web["Web app - Voice, trading, records and setup"]
  meta["Meta Cloud API - Shared service number"]
  api["Python API / FastAPI - Auth, scope, webhook and commands"]
  worker["Python ADK worker - Runner, drafts, documents, outbox"]
  db["PostgreSQL - Domain, journal, jobs and audit"]
  store["Private artifacts - Original audio and PDF versions"]
  sms["SMS OTP - Website phone verification"]
  stt["Sarvam - STT and optional read-out"]
  llm["Gemini - Structured action proposals"]
  web -->|"Audio / text / controls"| api
  api -->|"Verify login"| sms
  meta -->|"Signed events"| api
  api -->|"Durable jobs"| worker
  api -->|"Scoped reads / writes"| db
  worker -->|"Atomic domain operations"| db
  worker -->|"Evidence / documents"| store
  worker -->|"Audio"| stt
  worker -->|"Schema / context"| llm
  worker -->|"Outbox dispatch"| meta
```

## C4 Level 3: Components

```mermaid
flowchart TB
  ingress["Channel ingress - Web auth / signed webhooks"]
  identity["Identity / scope - Sender, membership, capabilities"]
  agent["Shared ADK coordinator - Gemini and cross-channel context"]
  draft["Draft / validation - Resolve, calculate and preview"]
  post["Posting service - Recheck, lock, journal, allocate"]
  query["Reports / queries - Deterministic scoped aggregates"]
  evidence["Evidence / audit - Sources, revisions and actor links"]
  docs["Document service - Canonical versioned statements"]
  outbox["Notifications / outbox - Web inbox and channel delivery"]
  ingress -->|"Route"| identity
  identity -->|"Allowed scope"| agent
  agent -->|"Propose"| draft
  draft -->|"Explicit confirmation"| post
  post -->|"Posted state"| query
  draft -->|"Source chain"| evidence
  post -->|"Snapshot job"| docs
  docs -->|"Document"| outbox
  post -->|"Saved receipt"| outbox
```

## Identity and business scope

```mermaid
flowchart TB
  user["app_user - id, name, language, status"]
  member["membership - workspace_id, user_id, preset"]
  workspace["workspace - id, business, timezone, settings"]
  channel["Verified identities - Phone OTP; optional WhatsApp"]
  session["ADK session store - Shared channel context; actor scope"]
  party["party / alias - workspace, party ID, name, locality"]
  user -->|"1 to many"| member
  workspace -->|"1 to many"| member
  user -->|"1 to many"| channel
  workspace -->|"1 to many"| party
  session -->|"Scoped to membership"| member
```

## Trading and accounting data

```mermaid
flowchart TB
  lot["lot / movements - farmer, unit, quantity movements"]
  sale["sale / deal - lot, buyer, gross, trade mode"]
  party["party - Stable farmer / buyer reference"]
  event["business_event - actor, channel, source, idempotency"]
  payment["payment / allocation - direction, party, amount, target"]
  journal["journal / lines - Balanced debit and credit entries"]
  document["document / settlement - source hash, serial, revision"]
  sale -->|"References"| lot
  lot -->|"Farmer"| party
  sale -->|"Buyer"| party
  sale -->|"Posted by"| event
  payment -->|"Posted by"| event
  event -->|"Balances"| journal
  document -->|"References sources"| event
```

## Draft and confirmation states

```mermaid
flowchart TB
  fields["Collecting fields - Missing or ambiguous information"]
  preview["Awaiting confirmation - Specific draft revision and hash"]
  confirmed["Commit checks - Current permission, stock and day"]
  cancel["Cancelled - No financial effect"]
  revision["New revision - Field patch or changed conditions"]
  posted["Committed - Event, journal, audit and outbox"]
  expired["Expired preview - Content retained; revalidate"]
  fields -->|"Complete"| preview
  preview -->|"Confirm intended revision"| confirmed
  confirmed -->|"Checks pass"| posted
  preview -->|"Cancel"| cancel
  preview -->|"Change"| revision
  confirmed -->|"Stale result"| revision
  revision -->|"Fresh preview"| preview
  preview -->|"Timeout"| expired
```

## Shared voice sale sequence

```mermaid
sequenceDiagram
  participant P0 as User
  participant P1 as Web / WhatsApp
  participant P2 as API
  participant P3 as Worker
  participant P4 as Ledger
  P0->>P1: Voice note
  P1->>P2: Verified channel input
  P2->>P4: Persist message and job
  P2->>P1: Acknowledge receipt
  P3->>P4: Claim job; resolve scope
  P3->>P3: Sarvam STT + Gemini proposal
  P3->>P4: Save draft and outbox
  P3->>P1: Send confirmation preview
  P0->>P1: Confirm referenced revision
  P1->>P2: Verified confirmation
  P2->>P4: Persist confirmation job
  P3->>P4: Recheck and commit atomically
  P3->>P1: Send saved receipt
```

## Authorised amendment sequence

```mermaid
sequenceDiagram
  participant P0 as Trusted munim
  participant P1 as Web / WhatsApp
  participant P2 as Worker
  participant P3 as Ledger
  participant P4 as Documents
  P0->>P1: Request specific correction
  P1->>P2: Verified source and membership
  P2->>P3: Check special permission and target
  P2->>P1: Preview full financial impact
  P0->>P1: Confirm amendment revision
  P1->>P2: Process confirmation
  P2->>P3: Lock; append adjustment and audit
  P2->>P4: Create revised source snapshot
  P4->>P3: Link previous document version
  P2->>P1: Return revised patti; notify owner
```

## Proposed Cloudflare deployment

```mermaid
flowchart TB
  meta["Meta Cloud API - Signed incoming events"]
  edge["Edge Worker / router - Verify, capture and route"]
  queue["Durable queue - Retryable job references"]
  browser["Web app user - Microphone and all workflows"]
  runtime["Python container - FastAPI + Google ADK Runner"]
  providers["Sarvam / Gemini - STT, interpretation, optional TTS"]
  postgres["Managed PostgreSQL - Ledger, jobs, ADK sessions"]
  r2["Private R2 artifacts - Raw events, audio and PDFs"]
  meta -->|"Webhook"| edge
  browser -->|"HTTPS"| edge
  edge -->|"Enqueue"| queue
  queue -->|"Run bounded job"| runtime
  edge -->|"API routing"| runtime
  runtime -->|"APIs"| providers
  runtime -->|"Durable data"| postgres
  runtime -->|"Artifacts"| r2
  edge -->|"Capture source"| r2
```

## Web microphone sequence

```mermaid
sequenceDiagram
  participant P0 as User
  participant P1 as Web app
  participant P2 as Python API
  participant P3 as ADK worker
  participant P4 as Records
  P0->>P1: Record and stop audio
  P1->>P2: Authenticated upload; stable ID
  P2->>P4: Persist source, audio and job
  P2->>P1: 202 received; job reference
  P3->>P4: Claim scoped job
  P3->>P3: Sarvam + Gemini / ADK
  P3->>P4: Persist draft revision
  P1->>P2: Poll scoped workflow
  P2->>P1: Preview current revision
  P0->>P1: Confirm draft revision
  P1->>P2: Authenticated confirm + hash
  P2->>P4: Lock; commit once; notify
  P2->>P1: Saved receipt and balances
```

## Cross-channel continuation

```mermaid
sequenceDiagram
  participant P0 as Linked user
  participant P1 as Web app
  participant P2 as WhatsApp
  participant P3 as Shared API
  participant P4 as Records
  P0->>P1: Speak sale
  P1->>P3: Verified web input
  P3->>P4: Create draft revision 1
  P3->>P1: Preview revision 1
  P0->>P2: Change rate on same draft
  P2->>P3: Signed sender; linked user
  P3->>P4: Patch to revision 2
  P3->>P2: Preview revision 2
  P1->>P3: Refresh shared workflow
  P3->>P1: Current revision 2
  P0->>P1: Confirm revision 2
  P1->>P3: Confirm exact revision / hash
  P3->>P4: One event, journal and receipt
  P2->>P3: Replay old confirmation
  P3->>P2: Stale; no additional posting
```
