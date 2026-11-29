# Slice 1 — Business, parties and confirmed arrivals

## User outcome

A new owner can open a mobile web app, verify their phone, set up a private business with explicit charges, add a farmer/buyer and confirm a lot arrival. The confirmed arrival persists and shows correct stock. A reviewer can exercise the same validation in a visibly separate no-key sample workspace.

## Included work

Build the repository, root multi-stage Dockerfile, Compose app/worker/PostgreSQL, lockfiles, health/readiness routes, migrations and the mobile UI shell. Serve the built frontend and API on one origin and port 8000.
Compose starts without .env. Provider absence is a visible configuration state. The reviewer entry works without pretending that real SMS or speech occurred.

Implement users, SMS challenge/session interfaces, session revocation, business setup, membership, owner/sales/payments/trusted presets and invite acceptance bound to the intended verified identity. Model invitations/permissions now; finish all staff user journeys in slice 4.
An owner may belong to multiple businesses. Each operation has explicit immutable business context; switching the UI selection cannot retarget an existing draft.

Implement party records, roles, scoped short references, original-script names, aliases and distinguishing details. Same names and shared phones must remain possible. Preview and confirm new parties; offer existing candidates rather than merging automatically.
Implement lot arrivals: confirmed farmer, crop, quantity/unit, charge snapshot and advance context. Multiple deliveries are separate arrival events. No advance is invented because it is mentioned twice. Add opening-entry support for known prior balances/advances with effective date/source; unknown prior balances remain labelled unknown.
Onboarding requires explicit fee/charge choice, including zero. Demonstration fees never silently populate a real business.

Build shared draft/confirmation infrastructure now. Confirming an arrival atomically writes the lot/stock movement and any confirmed handling-cost entries, audit and outbox. Declared zero charges can produce a stock-only event without a journal; when a financial journal exists it must be balanced and nonempty.
Use local private artifact storage adapter, durable source/job/outbox schema, a worker heartbeat and status API. No actual speech is needed to prove this slice.

## Suggested parallel assignments

| Owner | Task | File boundary |
|---|---|---|
| Primary/domain agent | Contracts, migrations, isolation, parties/lots and confirmation transaction | backend domain and migrations |
| Frontend agent | Mobile onboarding, party ambiguity, lot preview/confirmation and sample badge | frontend feature paths |
| QA/infrastructure agent | Compose/image, CI skeleton, non-owner DB role and slice tests | infrastructure, scripts, assigned tests |

Agree schemas before parallel coding. One owner edits root configuration and lockfiles. The primary runs the integrated path.

## User journeys

1. Start Compose from an environment without provider keys. Main screen offers isolated examples and a clearly explained real login.
2. With configured SMS, request OTP, verify once, create business, choose charges explicitly and open the workspace.
3. Create farmer Ramesh with locality, create buyer Salim, record prior balances through reviewed opening entries.
4. Draft 40 tomato crates. Before confirmation stock is unchanged. Confirm once: 40 available. Refresh/restart: same persisted state.
5. Add another Ramesh. A name-only request asks for the intended farmer; neither profile is merged.
6. An authenticated user of a second business attempts direct API/ID/artifact access and receives no data.

## Acceptance and tests

- S1-01: fresh Docker startup, no .env, no keys, main screen HTTP 200; app and worker ready after migrations.
- S1-02: OTP adapter success plus expiry, reuse, attempts, resend/rate limits and non-enumerating responses. Live SMS test separately gated on account setup.
- S1-03: missing SMS never falls back to a universal OTP or gains real membership.
- S1-04: correct business/actor scope for list/detail/create/update operations and background jobs, using the runtime DB role.
- S1-05: RLS rejects unscoped and cross-business reads/writes; pool connection reuse does not retain a previous business scope. Composite FK rejects cross-business party/lot references.
- S1-06: party name/phone collisions prompt correct selection; optional farmer phone; original script preserved.
- S1-07: lot draft/cancel has no confirmed stock or financial effect; duplicate confirmation yields one movement/receipt.
- S1-08: positive quantities, valid units, whole container counts unless explicit policy permits fractions, no guessed weight conversion.
- S1-09: handling charge arithmetic, opening sources and repeat arrival/advance distinctions are correct.
- S1-10: restart preserves records/artifacts; raw records, sessions and sample business are isolated.
- S1-11: browser journey works at 360px and larger widths with accessible labels, clear focus and useful errors.

## Completion evidence

Record migration command, clean startup command, API/browser test results, isolation-role identity and a redacted example arrival receipt in docs/evidence/slice-1.md. Commit only after relevant checks pass.
Missing live SMS allows continued development, with slice status “local verified / live SMS blocked”; it does not certify real phone login.
