# Voice-first full mandi day (D40) — black-box E2E

Script: `scripts/voice-day-e2e.py` (wrapper: `scripts/voice-day-e2e.sh [BASE_URL] [--audio|--audio-all] [--json out]`,
default base `http://localhost:18090`). It uses the Python standard library plus httpx from the backend venv:
`cd backend && uv run python -I ../scripts/voice-day-e2e.py --base URL`.

Labelling: a fresh synthetic email/password user and business are created on each run. Speech (Sarvam `saaras:v4`) and
interpretation (Gemini) calls are real. Nothing is mocked. Audio comes from macOS `say -v Lekha` and is converted to
ogg/opus with ffmpeg (system binary or `imageio_ffmpeg`), so the server's FFmpeg normalisation runs too. If opus is
unavailable it falls back to 16 kHz mono WAV.

## What it drives

Business setup: commission 6% farmer, labour 5.00/crate farmer, transport `none` (the notes do not mention transport).

| Step | Note (hi) | Expected drafts | Read-side assertions |
|---|---|---|---|
| 1 | 3 farmers + 40/20/50 crates tomato | 3 `party_create` (farmer) + 3 `lot_intake` | lots 40/20/50, labour Rs 550 accrued, payables -200/-100/-250 |
| 2 | 20 crates Ramesh → Suresh Traders @500 udhaar | `party_create` (buyer), then a resumed `sale` | gross 1000000, fee 60000, lot avail 20, due 1000000 |
| 3 | 10 crates Vighnesh → Suresh @450 udhaar | `sale` | fee 27000 (cumulative whole rupee), due 1450000 |
| 4 | Suresh 5000 cash received | `collection` | due 950000, cash +500000 |
| 5 | 200 hamali paid cash | `cost_payment` (labour) | labour payable 35000, cash 480000 |
| 6 | Vighnesh sale 10 → 8 crates | `amendment` (replace qty 8) | gross 360000, fee 21600, due 860000, original sale readable |
| 7a | "रमेश की पट्टी बनाओ" (lot NOT settled) | `settlement` | preview 1000000/60000/20000/0/920000 (gross/fee/labour/recovery/net), then the patti appears on `job.documents` after confirm |
| 7b | Vighnesh tomato lot "सेटल करो" | `settlement` | preview 360000/21600/10000/0/328400 |
| 7c | Ramesh lot patti again (now settled) | none (statement document) | `job.documents` non-empty, balances unchanged (rendering never posts) |
| 7d | Ramesh 9200 cash paid | `payout` | Ramesh payable 0, cash -440000 |
| 8a–c | return 20, close Ramesh lot, carry the other two | `lot_return`, `lot_close`, 2× `lot_carry` | stock 0/12/50, Ramesh lot closed |
| 8d | two new buyers: मोहन फ्रूट कंपनी, मोहन फ्रूट्स (Azadpur) | 2× `party_create` (buyer) | no money change |
| 8e | "मोहन फ्रूट कंपनी और मोहन फ्रूट्स एक ही हैं, मर्ज करो" | `party_merge` | source's canonical id = kept party; source hidden from `/api/parties?role=buyer`. If the assistant asks which one to keep, the question must name both parties or say "keep"; the script then answers "मोहन फ्रूट कंपनी को रखो" |
| 9 | आज का हिसाब बताओ | none | reply states today's live sales total (Rs 13,600 after the correction), no draft, balances unchanged |
| 10 | day close | `day_close` | business day closed |

Variant `--transport per_lot`: the business uses `per_lot_confirmed` transport. Step 1 expects ONE batched transport
question naming all three farmers. It answers "सब का 0" (override with `--transport-answer`) before confirming, and every lot draft must then carry
`transport_paise` "0".

After every step the script checks `/api/lots`, `/api/parties/{id}/balances` (farmer payable, buyer receivable, party
credit), `/api/reports/day-summary` (sales gross, commission, labour payable, buyer dues, farmer payable total, party credit) and
`/api/reports/cash-position` against amounts it computes itself. Step 1 also checks confirmation idempotency: replaying
with the same key returns the same receipt, a new key creates no second receipt, and the farmer count is unchanged.
Drafts of an unexpected kind or with a mismatched payload are reported and cancelled, never confirmed.

## D41 version of the script (auto-record; written 2026-11-30, not yet run)

Under D41, the script never confirms, except one explicit owner confirm for `party_merge`. If a complete draft is
still waiting for confirmation after 12 s, that is a FAIL ("NOT auto-recorded"). The script then confirms it only so
the rest of the day can continue. Each record is checked twice: through its committed draft (payload and receipt) and
through its `job.recorded[]` row (kind, receipt_ref, summary, plus amounts, quantity, rate and mode where relevant).
After that come the same balance, report and stock checks. An unexpected auto-recorded entry is reversed through the
HTTP undo and reported.

Added steps:

| Step | Note / action | Expected |
|---|---|---|
| 1 | 3 farmers + lots | 3 farmers + 3 lots recorded, zero confirms (per_lot: after one "सब का 0") |
| 2b | "माफ़ करना, रमेश 40 नहीं, सिर्फ 15 क्रेट टमाटर लाया था" (20 already sold) | refused with a question, nothing recorded, lot unchanged (40 received / 20 available) |
| 3b | "गणेश वाले टमाटर में से 5 क्रेट सुरेश ट्रेडर्स को उधार" (no rate) | a question, no receipt; the answer "450 रुपये क्रेट" records the sale 5×450 credit |
| 4b | step 4's note re-sent inside the duplicate window | no second record, balances unchanged |
| 4c | step 4's request replayed (same client_request_id) | same job id, `recorded[]` unchanged |
| 5b–5c | ₹1000 UPI collection, then "pichli entry galat hai, hata do" | reversing amendment that targets that collection; due amount restored |
| 5d–5e | ₹2000 bank collection, then `POST /api/workspaces/{id}/receipts/{draft_id}/undo` (twice) | 2xx; due amount restored; the second undo has no further effect; original kept |
| 8e | merge | waits for the one explicit owner confirm |

Scenario `pura-lot` (`--scenario pura-lot`; it is also part of the default `--scenario all`, in its own fresh
business): step 1, then the real user note "ओ रमेश का पूरा क्रेट्स सेल हो गया … फार्मर को कितना देना है?".
Expected, all with no taps and in this order (by receipt time):
1. new buyer Farhan;
2. the sale 40 × ₹400 = ₹16,000;
3. the settlement of Ramesh's lot (fee ₹960, hamali ₹200, transport 0, net ₹14,840);
4. a finalised patti created after the settlement receipt, whose net is ₹14,840.

The final reply (job reply or the latest assistant event) must state ₹14,840, use a direction word
(देना/payable/owe…), name Ramesh or the farmer, and contain no minus sign.

### Scenario `user-guide` (TESTING.md step by step)

`--scenario user-guide` follows `TESTING.md` in its own fresh business. Setup: commission paid by the farmer at 6%, no
labour charge, no transport charge. The 15 lines are sent as natural Hindi notes. After each step the script checks
the amounts in the "You should see" column, plus the balance and report checks against the independently computed
book. Step 6 must ask for the rate and record nothing. The held draft stays open, and step 7's answer must record it.
Step 1b: "माफ़ करना, गणेश 50 नहीं, 55 क्रेट लाया था।" must auto-record an amendment of Ganesh's arrival (replace the
quantity with 55). The lot id stays the same, Ganesh still has one lot, the original arrival stays committed with its
receipt, and the lot shows 55 received. Step 8 (changed by the lead after review) is a ₹5,000 cash payout to Ramesh; its preview must leave ₹10,040 payable.
Steps 11–13 check the reply figures (₹3,250 with a receivable word; ₹3,760 with an estimate word; ₹22,250 / ₹1,335 /
₹3,000 / ₹5,000), with no minus sign anywhere.

TESTING.md checked against the real rules:

| Step | TESTING.md | Real rules |
|---|---|---|
| 2 | net to Ramesh ₹15,040 (16,000 − 960) | ₹15,040 ✓ (no labour, so no hamali deduction) |
| 4 | that sale is now ₹4,000 | ₹4,000 ✓, commission on Vignesh's lot is ₹240 (cumulative) |
| 7 | sale ₹2,250 | ₹2,250 ✓, commission ₹135 |
| 8 (old) | labour cost ₹100 | Could not be recorded: `cost_payment` only settles labour already owed ("Only ₹0.00 of labour is owed."), and with no labour charge nothing is owed. The lead replaced this step. |
| 8 (new) | payout ₹5,000; Ramesh now owed ₹10,040 | ₹15,040 − ₹5,000 = ₹10,040 ✓ (taken from the payable, so not an advance) |
| 11 | Suresh owes ₹3,250 | ₹3,250 ✓ |
| 12 | Vignesh ₹3,760 (estimate) | ₹3,760 ✓ |
| 13 | sales ₹22,250, commission ₹1,335, collected ₹3,000, paid out ₹5,000 | all ✓. The cash position is −₹2,000, because there is no opening cash, so any reply quoting it must use words, not a minus sign |
| 1b | Ganesh's lot corrected to 55 | 55 ✓ (no labour charge, so the correction moves no money) |
| 14 | Vignesh 12, Ganesh 50 carried | 12 ✓ (20 − 8), 50 ✓ (55 − 5) |
| read-only | Farhan ₹16,000, Suresh ₹3,250, Ramesh owed ₹10,040 | all ✓ |

## Routing-guard verification, 2026-11-29 (separate stack `scribe-verify` on 18092, created 23:45 IST)

This stack includes s2's routing guards: a sale that gets lost now produces a nudge or a notice, and a hamali note is
rerouted to `cost_payment`. Steps 2 and 5 already use the two sentences that were misread before, byte for byte:
"रमेश वाले टमाटर में से 20 क्रेट सुरेश ट्रेडर्स को 500 रुपये क्रेट उधार" and "रमेश के लॉट पर 200 रुपये हमाली दी, नकद".

| Variant | Result |
|---|---|
| typed run 1 | 18/18 PASS, exit 0 |
| typed run 2 | 18/18 PASS, exit 0 |
| `--audio` run 1 | 18/18 PASS, exit 0 |
| `--audio` run 2 | 18/18 PASS, exit 0 |
| `--transport per_lot` ("सब का 0") | 18/18 PASS, exit 0 |

Stored interpretations on 18092:
- The step-2 sentence produced `party_create` + `sale` in all 5 runs. One run proposed the sale twice in the same turn,
  and only one sale draft surfaced, so the de-duplication worked.
- The step-5 sentence produced `cost_payment` in all 5 runs.

## Confirmation run 2026-11-29 (image created 17:56:33Z, includes the same-turn de-duplication fix for bug D)

| Variant | Result |
|---|---|
| typed | 18/18 PASS, exit 0 |
| `--audio` run 1 | 18/18 PASS, exit 0 |
| `--audio` run 2 | 18/18 PASS, exit 0 |
| `--transport per_lot` ("सब का 0") | 18/18 PASS, exit 0 |

All four had no failures. Step 1 produced exactly 3 farmer drafts and 3 lot drafts in each run, with no duplicate
arrival. Step 9 replied "Today's confirmed sales: 2, total ₹13,600.00." in each run.

### Run 2026-11-29, image created 17:56:33Z (migration 0011)

| Step | Typed | Audio (step 1 spoken) | per_lot transport, "सब का 0" |
|---|---|---|---|
| signup/login/business | PASS | PASS | PASS |
| 1 register 3 farmers + lots | PASS | PASS | PASS (one batched question, lots ready at transport 0) |
| 2 sale, new buyer | PASS | PASS | PASS |
| 3 sale, existing buyer | PASS | PASS | PASS |
| 4 collection / 5 hamali | PASS | PASS | PASS |
| 6 correction 10 → 8 | PASS | PASS | PASS |
| 7a patti on unsettled lot (settlement, then the patti) | PASS | PASS | PASS |
| 7b settle / 7c patti on settled lot / 7d payout | PASS | PASS | PASS |
| 8a return / 8b close / 8c carry ×2 | PASS | PASS | PASS |
| 8d two duplicate buyers / 8e merge | PASS | PASS | PASS (merge drafted directly: "Merge Mohan Fruits into Mohan Fruit Company") |
| 9 query ("Today's confirmed sales: 2, total ₹13,600.00.") | PASS | PASS | PASS |
| 10 day close | PASS | PASS | PASS |

Totals: 18/18 in each variant (typed taken from its second run). Exit code 0.

Interpretation flakiness seen on this image (product, model routing; the next typed run passed). In the first typed
run (11/18):
- Step 2: `missing draft: sale 20 x 500 credit; assistant said: 'Draft ready (not saved yet): New buyer Suresh
  Traders. ...'` Gemini proposed only the buyer. Its own discarded text promised that the sale would follow after the
  buyer was confirmed, but it never called `propose_sale`, so no sale was parked and the sale was silently dropped.
- Step 5: `missing draft: cost_payment labour Rs 200 cash; assistant said: 'Please tell me the crop, quantity, unit
  (crate/peti/bag/kg/quintal).'` The note "रमेश के लॉट पर 200 रुपये हमाली दी, नकद" was read as a new `lot_intake`
  with a cash advance of 20000 and flat labour of 20000.
- Steps 6, 7a, 7d, 8b and 10 failed as knock-ons. Without sale 1, the collection was allocated to the Vighnesh sale,
  so the correction answered "This entry has later dependent entries; reverse those first." Ramesh's lot had no sale,
  so the patti rendered without a settlement and stock was left for day close.

On the 17:44 image, the merge note (no party named to keep) twice got Gemini's question "which one to keep?". The
server replaced it with the neutral "Please check the details and say the entry again." On 17:56 the merge is drafted
directly.

### Earlier run, image created 17:44:21Z (superseded)

| Step | Typed | Audio (step 1 spoken) | per_lot transport, "सब का 0" |
|---|---|---|---|
| signup/login/business | PASS | PASS | PASS |
| 1 register 3 farmers + lots | PASS | PASS | PASS (one batched transport question, all lots ready at transport 0) |
| 2 sale, new buyer (buyer draft, then resumed sale) | PASS | PASS | PASS |
| 3 sale, existing buyer | PASS | PASS | PASS |
| 4 collection | PASS | PASS | PASS |
| 5 hamali cost payment | PASS | PASS | PASS |
| 6 correction 10 → 8 (amendment) | PASS | PASS | PASS |
| 7a patti on unsettled lot (settlement draft, then the patti) | PASS | PASS | PASS |
| 7b settle Vighnesh lot | PASS | PASS | PASS |
| 7c patti on settled lot (document only) | PASS | PASS | PASS |
| 7d payout | PASS | PASS | PASS |
| 8a return / 8b close / 8c carry ×2 | PASS | PASS | PASS |
| 9 query | PASS ("Today's confirmed sales: 2, total ₹13,600.00.") | PASS | PASS |
| 10 day close | PASS | PASS | PASS |

Totals: 16/16, 16/16 and 16/16. Exit code 0 for each.

One earlier `--audio` run on this image (15/16) failed step 1. In that run the interpreter proposed Ramesh's arrival
twice from one note. The server parked both (`voice_pending_sale` had 4 lot_intake rows, job attempts = 1, so this
was not a crash retry). After the farmer was confirmed, two "New lot: Ramesh (F-102), 40 crate Tomato" drafts
appeared. The script confirmed one and cancelled the duplicate. Exact output: `unexpected lot_intake draft ('New lot:
Ramesh (F-102), 40 crate Tomato'): lot ganesh 50 crate: farmer_id 4a3424af-…; cancelled`. The rerun passed. This is a
product guardrail gap: identical proposals in one turn are not de-duplicated, so a user who confirms both would
double the stock.

### Earlier run, image created 17:32:47Z (superseded)

| Step | Typed | Audio (step 1 spoken) | per_lot transport (typed) |
|---|---|---|---|
| signup/login/business | PASS | PASS | PASS |
| 1 register 3 farmers + lots | PASS | PASS | FAIL (bug C) |
| 2 sale, new buyer (buyer draft, then resumed sale) | PASS | PASS | FAIL (knock-on) |
| 3 sale, existing buyer | PASS | PASS | FAIL (knock-on) |
| 4 collection | PASS | PASS | PASS (becomes party credit, because there were no dues) |
| 5 hamali cost payment | PASS | PASS | FAIL (knock-on: no labour owed) |
| 6 correction 10 → 8 (amendment) | PASS | PASS | FAIL (knock-on) |
| 7a settlement | PASS | PASS | FAIL (knock-on) |
| 7b patti statement (document only) | PASS | PASS | FAIL (knock-on) |
| 7c payout | PASS | PASS | FAIL (knock-on: excess_as_advance asked) |
| 8a return / 8b close / 8c carry ×2 | PASS | PASS | FAIL (knock-on) |
| 9 query | PASS → FAIL after the stricter check (bug Q) | PASS (before the stricter check) | PASS |
| 10 day close | PASS | PASS | PASS |

The first typed and audio runs were 15/15. The query step then gained an assertion that the reply states today's live
sales total. The latest typed run is 14/15: step 9 fails on bug Q. Sarvam transcript of the step-1 audio: "आज 3 फार्मर्स
आए हैं, रमेश, विघ्नेश और गणेश। रमेश 40 क्रेप टमाटर, विघ्नेश 20 क्रेप टमाटर, गणेश 50 क्रेप्स तो में तो। यह रजिस्टर करो।"

Product bugs:

- Q (step 9): `reply does not state today's live sales total Rs 13,600 (2 sales; amended originals excluded): "Today's
  confirmed sales: 3, total ₹18,100.00."` `query_today_sales` (`backend/app/voice/tools.py:1088`) sums every `sale`
  row posted today, including the original that the amendment superseded (10000 + 4500 + 3600). It needs the live-sale
  filter that the reports use. `/api/reports/day-summary` correctly shows 1360000.
- C (per_lot step 1): `transport answer not applied: stage=clarification reply='I could not find an entry in this
  note. Please say it again.'` The batched question itself was correct: "Transport charge for Vighnesh, Ganesh, Ramesh
  lots? (₹ each, or say 0)". But `answer_transport` is not in the tool list returned by `build_tools`
  (`backend/app/voice/agent.py:330`), although the instructions reference it. The model replied "मैं 'answer_transport'
  नाम के टूल का उपयोग नहीं कर सकता". The resumed lot drafts then came back blocked on `transport_paise` and the script
  cancelled them. `propose_correction` is also missing from that list.

Script fixes this round: `transport_answer` uses the lead's wording "sab ka 0". Typed Devanagari "सब का 0" also failed,
for the same reason C. The query step checks the sales total, and day-summary sales gross is asserted after every step.
