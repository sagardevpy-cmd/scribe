# Slice 3 — Payments, brokerage and canonical statements

## User outcome

The owner can reconcile connected sale, buyer and farmer accounts; confirm collections, advances and payouts; choose full settlement or fee-only brokerage; finalise a lot settlement; and download/print accurate lot and daily pattis.

## Included work

Implement posting services and subledgers for buyer collections, farmer payouts, advances, recovery, opening balances, commission receivables/income and labour/transport liabilities. The same draft/confirm controller applies to all economic changes.
Configure each commission payer independently. Only labour/hamali and transport are additional charge categories. Snapshot rate/basis/payer/rounding on the lot/deal. Changes to defaults cannot rewrite historical lots.
Use cumulative eligible gross × percentage, ROUND_HALF_UP to whole rupees for the baseline policy, stored in paise; post only deltas as parcels accrue. Other rounding behavior must be explicit and tested.
Keep commission income separate from third-party labour/transport liabilities.

Full settlement posts produce buyer receivable/farmer payable and the agreed fees/costs. Fee-only brokerage posts only the broker's earned fees and collections; direct buyer-to-farmer produce value remains informational.
Cash sales include collection atomically. Partial payments allocate explicitly; absent a target, oldest eligible debt first with editable allocation preview. Excess becomes identified unapplied credit, never hidden income or an automatic refund.
A farmer payout can occur before buyer collection. It does not reduce buyer receivables. An outgoing amount exceeding payable requires explicit treatment as a new advance.
Opening advances are opening entries rather than fictional current-day cash movements. Balance confirmed opening receivables/payables/advances against an explicit opening control account; import verified opening cash separately. Preserve unknown opening balances as unknown. Refer to the opening/excess-credit matrix in api-data-contracts.md.

Finalising a settlement recovers a selected advance once, capped at positive available proceeds. Unrecovered advance carries forward. Costs exceeding proceeds are visible without invented loans. Repeated document rendering never reapplies deductions.
Build lot patti, daily farmer patti, buyer ledger/statement, lot-stock report, cash/dues/commission summaries and CSV/export controls appropriate to permissions.
Use the source's report definitions: underlying produce sales volume (label fee-only trades separately), posted commission accruals/adjustments, actual recorded collections and farmer payouts by mode, closing buyer dues, farmer payable separately from outstanding advances, and open carried lots by farmer/crop. Cash position uses separately verified opening cash plus recorded inflows minus outflows and flags incomplete openings. Exclude drafts; label prior-period adjustments instead of duplicating original sales in today's volume. Provide scoped record search and auditable exports.
Render canonical snapshot/versioned PDFs with fonts/shaping for Hindi, Telugu, Tamil, Marathi, Punjabi and Bengali. Preserve prior versions; authorised downloads/private expiring delivery URLs; browser/PDF printing is baseline.
Statements show business, party/lot refs, crop, quantity movements, gross, farmer/buyer fee distinction, labour, transport, recovery, prior payouts and remaining payable. Open/carried lots remain labelled open.
If optional read-out is enabled, use a separate TTS adapter with text from the canonical amounts, test pronunciation and retain text/PDF when TTS fails. No unconstrained amount rewriting.

## Suggested parallel assignments

- Domain/accounting agent: matrix, allocations, settlement and correction-ready journal links.
- Frontend agent: payment/advance previews, account histories, statement views and accessible print/download.
- Documents agent: snapshot schemas, serials, native-script PDF rendering and storage adapter.
- QA agent: golden fixture, independent reconciliation, rounding and brokerage contrasts.

Agree snapshot/account schemas first. Primary reviews every posting and runs the combined golden scenario.

## Required golden fixture

Fictional full-settlement agency: Ramesh F-104 of Baldi, tomato lot L-072, 40 crates; prior advance ₹2,000; farmer fee 6%; labour ₹5 per received crate; transport ₹0; Salim opening due ₹6,500.

| Event | Expected result |
|---|---|
| Confirm 40-crate arrival | 40 available; labour ₹200; opening advance source explicit |
| Salim 12 × ₹340 credit | Gross ₹4,080; 28 left; Salim due ₹10,580 |
| Pappu 18 × ₹330 cash | Gross ₹5,940; 10 left; one matching collection |
| Gupta 10 × ₹320 credit | Gross ₹3,200; 0 left |
| Finalise settlement | Gross ₹13,220; fee ₹793; labour ₹200; recovery ₹2,000; net ₹10,227 |
| Render lot and daily pattis | Same source postings; no new economic event |
| Salim pays ₹5,000 | Due ₹5,580; lot gross unchanged |
| Replay confirmation/reprint | Same balances; no duplicate recovery |

Use a separate fixture for correction demos, so altered rates do not invalidate the baseline comparison.

## Acceptance and tests

- S3-01 complete golden fixture through APIs and browser with independently asserted outputs.
- S3-02 gross ₹1,000, farmer fee ₹20, buyer fee ₹10 -> farmer payable ₹980, buyer due ₹1,010, fee income ₹30.
- S3-03 same fee-only trade -> fee receivables ₹20/₹10, no ₹1,000 broker principal debt/cash/payable.
- S3-04 ₹1,500 proceeds / ₹2,000 advance -> recovery ₹1,500, payable ₹0, advance remaining ₹500; repeat patti unchanged.
- S3-05 ₹1,000 untargeted collection against older ₹3,000/newer ₹2,000 -> ₹2,000/₹2,000; explicit override separately verified.
- S3-06 partial receipt ₹400 against ₹1,010 -> ₹610; excess collection handled explicitly.
- S3-07 payout before collection, partial payout and explicit new advance remain independent and reconciled.
- S3-08 cumulative rounding agrees with total eligible lot fee across many parcels; replay neither loses nor doubles the delta.
- S3-09 report/subledger/journal totals reconcile; every posted financial journal has required balanced lines, enforced at commit.
- S3-10 document reprint/delivery/TTS failure cannot mutate money; prior PDF bytes/snapshot hashes retained.
- S3-11 native-script PDF text is readable/selectable with visible amount correctness and no missing glyphs; private links enforce current scope/expiry.
- S3-12 user-entered ordinary sale/payment magnitudes are validated; unsupported units and ambiguous charges fail. Signed journal adjustments/reversals and legitimately negative net farmer positions remain representable; do not apply a blanket ban on negative ledger balances.
- S3-13 distinct concurrent collection/settlement/payout drafts cannot allocate the same debt/payable/advance twice. Recompute under allocation/advance/payable locks and return a fresh preview if the economic result changed.
- S3-14 confirmed opening receivables/payables/advances and verified cash have balanced opening-control offsets without fictional current-day income/cash flows. Excess collection remains an identified party credit and is allocated at most once.

## Completion evidence

docs/evidence/slice-3.md includes the arithmetic table, journal/quantity reconciliation, test commands, sample fictional statement revisions and documented rounding policy. A rendered PDF is not a substitute for ledger reconciliation.
