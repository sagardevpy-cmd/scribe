# Architecture diagram sources

Source: TradeScribe-C4-and-Architecture-Diagrams.md, version 1.3, 29 November 2026. This file is version 1.4 "as built" (30 November 2026): the eleven diagrams are updated to match the implemented system. ../plan/api-data-contracts.md and ../plan/slice-1-contract.md remain the normative contracts.

## Changes from 1.3

- Hosting: one Render free web service (Docker) with the durable worker running in the same process, Neon PostgreSQL, and artifacts stored in Postgres (`ARTIFACT_BACKEND=postgres`). Local Compose still runs separate app, worker and db containers (D31, D35). The Cloudflare Containers/R2 proposal was not adopted.
- Web login uses email and password. Phone SMS OTP is switched off (D38).
- WhatsApp is switched off until a WhatsApp Business Account exists. The code is kept and its routes return 404 (D39).
- The product is voice-only after login. Screens are read-only, with a Speak action. A typed box in the assistant is used only when the mic is unavailable, and it goes through the same pipeline (D40).
- Complete voice entries are recorded automatically through the confirm controller. Incomplete or ambiguous notes get a question instead. Undo and voice corrections post reversing amendments. A party merge still needs one tap (D41).
- An agentic assistant runs on each turn: business snapshot, Gemini via ADK, then serialised tools that each record and return their result. A server-side grounding check validates the reply, and all arithmetic goes through tools (D42).

---

# TradeScribe - C4 and Architecture Diagrams

Version 1.4 (as built) | Python + Google ADK | 30 November 2026

## C4 Level 1: System context

```mermaid
flowchart TB
  owner["Owner / agent - Runs own commission business"]
  munim["Invited munim - Records authorised business work"]
  app["TradeScribe web app - Voice-only bookkeeping, read-only views"]
  auth["Email + password - Built-in sign-in; SMS OTP off (D38)"]
  farmer["Farmer - Receives patti; no app account"]
  meta["Meta WhatsApp - Optional channel; disabled (D39)"]
  sarvam["Sarvam AI - Saaras speech-to-text"]
  gemini["Gemini via Google ADK - Agent reasoning and tool calls"]
  neon["Neon PostgreSQL - Ledger, jobs, artifacts, ADK sessions"]
  render["Render - Hosts the single web service"]
  owner -->|"Browser: speak, view"| app
  munim -->|"Browser: speak, view"| app
  app -->|"Sign-in"| auth
  app -->|"Audio"| sarvam
  app -->|"Snapshot + tools"| gemini
  app -->|"Durable state"| neon
  render -->|"Runs"| app
  app -.->|"Disabled"| meta
  app -->|"Printed / shared patti"| farmer
```

## C4 Level 2: Containers

```mermaid
flowchart TB
  browser["React SPA - Assistant (mic / typed fallback) and read-only views"]
  subgraph render["Render web service (one Docker image)"]
    api["FastAPI - /api, auth, scope, SPA static files"]
    worker["In-process worker - Durable jobs + outbox (RUN_WORKER_IN_PROCESS)"]
  end
  db["Neon PostgreSQL - Domain, journal, jobs, audit, artifact_blob, adk schema"]
  stt["Sarvam - Saaras STT"]
  llm["Gemini via Google ADK - Agent turn"]
  browser -->|"HTTPS, cookie session + CSRF"| api
  api -->|"Persist message + job"| db
  worker -->|"Claim job (SKIP LOCKED)"| db
  worker -->|"Audio"| stt
  worker -->|"Snapshot, tool results"| llm
  worker -->|"Atomic domain operations under RLS"| db
```

Local development runs the same image as separate Compose services: `migrate`, `app`, `worker` and `db` (PostgreSQL), plus a private artifact volume.

## C4 Level 3: Components

```mermaid
flowchart TB
  ingest["Ingest - Upload / typed text to message + durable job"]
  stt["Transcribe - Sarvam Saaras"]
  ctx["Context snapshot - Settings, parties + balances, open lots, today, recent records"]
  agent["Agent turn - ADK / Gemini plans steps"]
  tools["Serialised tools - Resolve ids, validate, one at a time"]
  draft["Draft service - Revision + preview hash"]
  auto["Auto-record - Confirm controller, rechecks in one transaction"]
  answers["Answer tools + calculator - Payable, dues, lot, day, commission, cash"]
  ground["Grounding check - Amounts and record claims vs tool results"]
  reply["Reply - In user's language; safety-net templates"]
  activity["Activity feed - Recorded entries"]
  undo["Undo - Reversing amendment"]
  docs["Documents / patti - Versioned PDFs"]
  dayclose["Day close - Snapshot and lock"]
  ledger["Accounting / journal - Balanced, immutable postings"]
  ingest --> stt --> agent
  ctx --> agent
  agent -->|"Tool call"| tools
  tools -->|"Record"| draft
  draft -->|"Complete"| auto
  auto -->|"Post"| ledger
  tools -->|"Question"| answers
  answers -->|"Reads"| ledger
  tools -->|"Result"| agent
  agent -->|"Draft reply"| ground
  ground --> reply
  ledger --> activity
  undo -->|"Reverse via confirm controller"| ledger
  ledger --> docs
  ledger --> dayclose
```

## Identity and business scope

```mermaid
flowchart TB
  user["app_user - id, email, password hash, language"]
  member["membership - workspace_id, user_id, preset"]
  workspace["workspace - id, business, timezone, settings"]
  invite["staff invite - Bound to invited email"]
  session["ADK session (adk schema) - user_id = workspace:actor, session = conversation"]
  party["party / alias - workspace, party ID, name, locality"]
  user -->|"1 to many"| member
  workspace -->|"1 to many"| member
  invite -->|"Accept creates"| member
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
  amend["amendment - Reverses or replaces; original kept"]
  sale -->|"References"| lot
  lot -->|"Farmer"| party
  sale -->|"Buyer"| party
  sale -->|"Posted by"| event
  payment -->|"Posted by"| event
  event -->|"Balances"| journal
  document -->|"References sources"| event
  amend -->|"Targets"| event
```

## Draft and confirmation states

```mermaid
flowchart TB
  fields["Open draft - Missing or ambiguous fields"]
  question["Follow-up question - Asked by voice reply"]
  complete["Complete draft - Revision + preview hash"]
  auto["Auto-confirm - Confirm controller, idempotency key"]
  checks["Commit checks - Membership, stock, day state, outcome"]
  posted["Committed - Event, journal, audit, activity"]
  merge["Party merge - Awaiting explicit tap"]
  reverse["Undo / correction - Reversing amendment"]
  stale["Stale outcome - Fresh preview"]
  fields -->|"Ask"| question
  question -->|"Answered"| complete
  fields -->|"Filled"| complete
  complete -->|"Not a merge"| auto
  complete -->|"Merge"| merge
  merge -->|"Confirm tap"| checks
  auto --> checks
  checks -->|"Pass"| posted
  checks -->|"Changed"| stale
  stale --> complete
  posted -->|"Undo or voice fix"| reverse
  reverse -->|"Original kept"| posted
```

## Agentic voice sequence (multi-step note)

Example note: "Farhan is a new buyer; he bought 10 crates from Ramesh's lot at 400. Settle the lot, make the patti, and tell me what Ramesh is owed."

```mermaid
sequenceDiagram
  participant U as User
  participant W as Web app
  participant A as API
  participant K as Worker / agent
  participant T as Tools
  participant L as Ledger
  U->>W: Voice note
  W->>A: Upload (or typed fallback)
  A->>L: Persist message + job
  A->>W: 202 received
  K->>L: Claim job, build snapshot
  K->>K: Sarvam STT, Gemini plans
  K->>T: propose_party (Farhan, buyer)
  T->>L: Auto-record party
  T->>K: Recorded result
  K->>T: propose_sale
  T->>L: Auto-record sale
  T->>K: Recorded result
  K->>T: propose_settlement
  T->>L: Auto-record settlement
  T->>K: Recorded result
  K->>T: issue_statement (patti)
  T->>L: Create document version
  T->>K: Document result
  K->>T: answer_farmer_payable
  T->>L: Read balances
  T->>K: Exact amount
  K->>K: Write reply, grounding check
  K->>L: Save reply + records
  W->>A: Poll conversation
  A->>W: Reply + recorded table
```

## Authorised amendment / undo sequence

```mermaid
sequenceDiagram
  participant U as Owner / trusted munim
  participant W as Web app
  participant K as Worker / agent
  participant L as Ledger
  participant D as Documents
  alt Undo action
    U->>W: Tap Undo on a recorded entry
    W->>L: POST receipts/{draft_id}/undo
  else Voice correction
    U->>W: "Rate was 380, not 400"
    W->>K: Note through same pipeline
    K->>L: propose_correction (resolve target)
  end
  L->>L: Check permission, lock, recheck
  L->>L: Append reversing / replacing amendment
  L->>D: Revised source snapshot if affected
  D->>L: Link previous document version
  L->>W: New receipt, original kept in history
```

## Deployment (as built: Render + Neon)

```mermaid
flowchart TB
  browser["Browser - SPA, mic, read-only views"]
  subgraph render["Render free web service (Docker, region ohio)"]
    start["Start - Advisory-locked migrate"]
    api["uvicorn FastAPI - API + SPA on $PORT"]
    worker["In-process durable worker - Jobs resume after spin-down"]
  end
  neon["Neon PostgreSQL (us-east-2) - scribe_app runtime role, RLS"]
  blobs["artifact_blob table - Audio + PDFs, 16 MB max, RLS"]
  providers["Sarvam STT / Gemini - Server-side keys"]
  browser -->|"HTTPS"| api
  start --> api
  api --> neon
  worker --> neon
  worker -->|"Artifacts"| blobs
  blobs --- neon
  worker -->|"APIs"| providers
```

An earlier proposal (Cloudflare Worker + Containers + R2) was dropped because it needs a paid plan (D31, D35).

## Web microphone sequence

```mermaid
sequenceDiagram
  participant U as User
  participant W as Web app
  participant A as FastAPI
  participant K as Worker / agent
  participant L as Records
  alt Mic available
    U->>W: Record and stop audio
    W->>A: Authenticated upload, stable ID
  else Mic unavailable
    U->>W: Type note in assistant
    W->>A: Text message, stable ID
  end
  A->>L: Persist source, artifact and job
  A->>W: 202 received, job reference
  K->>L: Claim scoped job
  K->>K: STT (audio only) + agent turn
  K->>L: Auto-record complete drafts
  W->>A: Poll conversation
  A->>W: Reply, recorded table or question
```

## Cross-channel continuation (WhatsApp disabled, D39)

```mermaid
sequenceDiagram
  participant U as Linked user
  participant W as Web app
  participant P as WhatsApp (disabled)
  participant A as Shared API
  participant L as Records
  U->>W: Speak sale
  W->>A: Verified web input
  A->>L: Auto-record, conversation history
  Note over P,A: When re-enabled, WhatsApp notes join the same conversation and pipeline
  P--xA: Webhook returns 404 while WHATSAPP_ENABLED=false
```
