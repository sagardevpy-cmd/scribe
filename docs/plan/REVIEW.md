# Scope and contract review

Reviewed: 29 November 2026. Review scope: original user instructions, confirmed clarifications, the supplied version 1.3 product/system baseline and its eleven editable diagrams, and every planning document/installer in this pack.

The first pack was not fully clean. The findings below were corrected in this revision. This review found no remaining intended product-scope divergence after those corrections. This is a planning review, not evidence that the application, accounting engine, providers or deployment have been implemented/tested.

## Corrected findings

| ID | Finding in initial pack | Severity | Correction |
|---|---|---|---|
| REV-01 | PDF text extraction had page markers but omitted the actual eleven visual diagrams | High | Added the complete editable source diagrams and clarified historical hosting/adapter notes |
| REV-02 | Grouped acceptance matrix said 16 WEB cases and F-02…F-09; source contains WEB-01…18 and F-10 | High | Corrected counts and added source-acceptance.csv with all 99 explicit source IDs plus the golden alias F-01 |
| REV-03 | I-10 duplicate merge was mapped as covered but slice 4 said “if offered/exposed” | High | Made owner-reviewed merge required with preserved IDs/history, explicit authority and shared preview/confirmation |
| REV-04 | Commit contract stressed stock/idempotency but did not explicitly serialize competing debt/advance/payable allocations or day-close/revocation races | High | Added aggregate locking/serialization rules and dedicated adversarial scenarios across distinct drafts |
| REV-05 | Opening/excess-credit prose lacked complete balanced offsets; blanket negative-amount rejection could conflict with reversals/negative farmer positions | High | Specified opening control and party-credit postings, preserved signed balances/adjustments and limited magnitude validation to appropriate inputs |
| REV-06 | Suggested API inventory omitted several already-required workflows, monetary wire units were implicit and sync/async confirmation diagrams could be read differently | Medium | Added the operation inventory, exact paise/decimal wire types and web-versus-webhook response semantics |
| REV-07 | Optional usage versus required implementation, failed-source day-close exceptions and submission deliverables were not precise enough | Medium | Added explicit scope/precedence rules, visible owner exceptions, required artifact preparation and distinct external publication gates |

The restored recovery objectives and report definitions are source details, not added product features. Monetary wire encoding, opening offsets and locking are technical clarifications of existing behavior. Eleven original diagram sources are retained as reference, not silently rewritten to erase historical candidate choices.

## Scope preserved

| Requirement | Reviewed outcome |
|---|---|
| Exactly five slices | Unchanged; each includes UI/API/persistence/tests |
| One frontend/backend repository | Unchanged: sagardevpy-cmd/scribe |
| Required branch before development | Unchanged: feat-scribe-system; no automatic main merge |
| Python FastAPI + Google ADK | Unchanged; business logic stays Python |
| Sarvam + Gemini | Unchanged; actual compatible versions verified during implementation |
| Neon + private R2 + Cloudflare Containers | Unchanged selected route; paid access/budget still external inputs |
| Complete independent web app + optional linked WhatsApp usage | Unchanged; channel implementation/parity remains required |
| Owner/staff/independent-broker modes; full settlement and fee-only | Unchanged |
| Explicit charges, previews/confirmation, exact money and one economic effect | Unchanged |
| Advances, payments, pattis, carry/return, day-close, amendments and evidence | Unchanged; omitted/ambiguous wording repaired |
| Six-language real-speaker matrix | Unchanged; all results initially NOT_RUN |
| Optional TTS/farmer sending/thermal and no PWA requirement | Original conditional nature retained; required safety behavior applies when used |
| Root Docker/Compose, fixed port, .env.example, no-key main screen | Unchanged; port 8000 remains a labelled planning default |
| No OpenSpec, secrets in Git or automated authorship credits | Unchanged |
| Development/testing/verified commits/deployment | Unchanged; blocked real gates cannot be passed by mocks |

## Acceptance traceability

source-acceptance.csv contains 100 planned scenarios: 99 explicitly numbered source cases (F/I/C/D/R/ADK/HOST/POL/WEB) and the source's unnumbered golden fixture under local alias F-01. Each has source page/expected behavior, owner slice, release gate, planned check name and initial NOT_RUN state. It does not assert that test files already exist.

The six-language results table also remains NOT_RUN; optional TTS is disabled. No live credentials, consented speaker recordings, service-number eligibility, paid plan, retention policy or deployment success is inferred from documentation.

## Remaining implementation decisions and external gates

Claude must refine concrete schemas, compatible dependency/model versions and lock/migration implementation before parallel coding. The default line-gross rounding and wire units are now explicit and must be snapshotted. These are bounded technical tasks within the fixed contracts, not permission to reduce scope.
Live SMS provider, provider/account credentials, authorized spend limits, production retention/user notice, test recipients and actual-speaker recordings require real inputs. Missing ones keep the affected live/launch gate blocked while independent implementation continues.
Publishing/submitting the video or hackathon entry requires the owner's authorized destination/action; preparing their required artifacts remains in the release slice.

## Package verification boundaries

Checks cover source-case completeness/uniqueness, all five slice files, eleven Mermaid diagrams, internal path references, exact fixture arithmetic, preserved source text, ZIP/manifest integrity and installer safety behavior. Application and live-provider tests have not been run.
The installer still refuses differing existing files. If an earlier pack was already installed or implementation began, reconcile this revision against that checkout; do not force-overwrite user changes.
