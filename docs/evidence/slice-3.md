# Slice 3 evidence — payments, brokerage, settlements, canonical statements

Date: 2026-11-29. Environment: Linux test container (`scripts/test-backend-docker.sh`, runtime Pango/HarfBuzz/Noto libs) against PostgreSQL 16; browser suite against the integrated image (compose project scribe-e2e, port 8010).

| Check | Result |
|---|---|
| Golden fixture F-01 end to end through the API (`tests/test_golden_fixture.py`) | pass: fees 245/356/192 = 793; stock 40→28→10→0; Salim 10,580 → 5,580 after ₹5,000 (oldest debt first); settlement gross 13,220, fee 793, labour 200, recovery 2,000, net 10,227; replay posts nothing; second settlement refused |
| F-02…F-10, POL-01…03, oversell race (4 concurrent confirms → exactly 2 saved), competing collections, settlement vs payout race, Hypothesis rounding | pass (`test_accounting_*.py`, `test_sales_core.py`) |
| Reversals: intake 40→35 nets received 35 / available 35; return reversal restores stock | pass (`test_accounting_reversal.py`) |
| Documents: lot patti / farmer daily patti / buyer statement, serials and revisions, reprint posts nothing, cross-workspace 404, PDFs in hi, mr, te, ta, pa, bn with embedded Noto fonts | pass (`test_documents_patti.py`, Linux only) |
| Reports and CSV exports (day summary, lot stock, buyer dues, farmer payables, commission, cash position) | pass (`test_reports_exports.py`) |
| Optional farmer delivery (D34): blocked `not_configured` without Meta credentials; configured confirm queues one outbox text row only | pass (`test_documents_delivery.py`) |
| Live API golden flow | see slice-2-smoke.md (13,220 / 793 / 200 / 2,000 / 10,227 observed) |
| Browser (s3-money.spec.ts) | pass: FIFO collection with ₹920 buyer credit, settlement 13,220/793/200, lot patti PDF 200 application/pdf, axe + 360px |

Known limitation: copying/searching text from Hindi, Marathi, Tamil, Punjabi and Bengali PDFs can yield scrambled characters (WeasyPrint glyph-to-text mapping); printed output and amounts are correct. TTS read-out disabled (D34) — not passed.
