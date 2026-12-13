import { expect, test, type Page } from "@playwright/test";
import { openSample, uniqueSuffix } from "./helpers";
import { api, confirmViaApi, createDraft, createLot, expectNoAxeViolations, findParty } from "./s2-helpers";
import { createAndConfirm } from "./s4-helpers";

// D41 (auto-record): complete notes are recorded by the server and shown as a "Recorded" table with Undo.
// The job API is MOCKED (no model call). Every receipt, draft and Undo is REAL: drafts are created and
// recorded through the same confirm API the server uses, and Undo hits the real undo endpoint.

type JobBody = Record<string, unknown>;
const JOB_ID = "00000000-0000-4000-8000-0000000000e1";

async function mockJob(page: Page, state: { body: JobBody }): Promise<void> {
  await page.route("**/api/messages/text", (route) =>
    route.fulfill({ status: 202, contentType: "application/json", body: JSON.stringify({ source_id: "src-e1", job_id: JOB_ID, conversation_id: "conv-e1", state: "received" }) }),
  );
  await page.route(`**/api/jobs/${JOB_ID}`, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ job_id: JOB_ID, source_id: "src-e1", conversation_id: "conv-e1", kind: "text", transcript: null, clarification: null, error: null, ...state.body }),
    }),
  );
}

async function say(page: Page, ws: string, text: string): Promise<void> {
  await page.goto(`/w/${ws}/assistant`);
  await page.getByLabel("क्या हुआ?").fill(text);
  await page.getByRole("button", { name: "भेजें", exact: true }).click();
}

function rows(page: Page) {
  return page.locator('[data-testid="recorded-row"], [data-testid="recorded-card"]');
}

test("a complete note shows a Recorded table (cards on phones); Undo reverses one entry for real", async ({ page }) => {
  const ws = await openSample(page);
  const lot = await createLot(page, ws);
  const salim = await findParty(page, ws, "Salim Traders");
  const sale = await createDraft(page, ws, "/api/sales/drafts", { lot_id: lot.id, buyer_id: salim.id, quantity: "12", rate_rupees: "340", price_unit: "crate", payment_mode: "credit" });
  const saleRes = (await confirmViaApi(page, ws, sale)) as { receipt: { short_ref: string } };
  const coll = await createDraft(page, ws, "/api/collections/drafts", { party_id: salim.id, amount_paise: "200000", mode: "cash" });
  const collRes = (await confirmViaApi(page, ws, coll)) as { receipt: { short_ref: string } };

  await mockJob(page, {
    body: {
      stage: "recorded",
      state: "recorded",
      reply: "Recorded 2 entries.",
      draft_ids: [sale.id, coll.id],
      drafts: [],
      recorded: [
        { draft_id: sale.id, kind: "sale", receipt_ref: saleRes.receipt.short_ref, summary: "Sale", party: `Salim Traders (${salim.short_ref})`, crop: "Tomato", quantity: "12", unit: "crate", rate: "340.00", amount_paise: "408000", payment_mode: "credit" },
        { draft_id: coll.id, kind: "collection", receipt_ref: collRes.receipt.short_ref, summary: "Money received", party: `Salim Traders (${salim.short_ref})`, amount_paise: "200000", payment_mode: "cash" },
      ],
    },
  });
  await say(page, ws, "Ramesh ka tamatar barah crate teen sau chalees Salim udhaar, aur Salim ne 2000 cash diye");

  await expect(page.getByTestId("recorded")).toBeVisible();
  await expect(rows(page)).toHaveCount(2);
  const saleRow = rows(page).filter({ hasText: "Sale" });
  await expect(saleRow).toContainText("Salim Traders");
  await expect(saleRow).toContainText("Tomato · 12 crates");
  await expect(saleRow).toContainText("₹340.00/crate");
  await expect(saleRow).toContainText("₹4,080.00");
  await expect(saleRow).toContainText("Credit");
  await expect(saleRow).toContainText(saleRes.receipt.short_ref);
  await expect(page.getByTestId("job-draft")).toHaveCount(0);
  await expect(page.getByTestId("draft-confirm")).toHaveCount(0);
  await expectNoAxeViolations(page, "recorded table");

  const before = await api<{ available_quantity: string }>(page, ws, "GET", `/api/lots/${lot.id}`);
  expect(before.body.available_quantity).toBe("28");
  // The ₹2,000 collection is allocated to this sale, so the server refuses to reverse the sale first.
  await saleRow.getByTestId("recorded-undo").click();
  await expect(saleRow).toContainText(/Can't undo|dependent/i);
  await expect(saleRow.getByTestId("recorded-undone")).toHaveCount(0);
  // Undo the dependent collection, then the sale.
  const collRow = rows(page).filter({ hasText: "Money received" });
  await collRow.getByTestId("recorded-undo").click();
  await expect(collRow.getByTestId("recorded-undone")).toContainText(/वापस ले लिया \(R-\d+\)/);
  await saleRow.getByTestId("recorded-undo").click();
  await expect(saleRow.getByTestId("recorded-undone")).toContainText(/वापस ले लिया \(R-\d+\)/);
  await expect(saleRow).toHaveAttribute("data-undone", "true");
  const after = await api<{ available_quantity: string }>(page, ws, "GET", `/api/lots/${lot.id}`);
  expect(after.body.available_quantity, "undo restored the stock").toBe("40");
});

test("an incomplete note shows the question prominently, no table, and the open item as Needs your answer", async ({ page }) => {
  const ws = await openSample(page);
  const lot = await createLot(page, ws);
  const salim = await findParty(page, ws, "Salim Traders");
  const blocked = await createDraft(page, ws, "/api/sales/drafts", { lot_id: lot.id, buyer_id: salim.id, quantity: "12", price_unit: "crate", payment_mode: "credit" });
  await mockJob(page, {
    body: {
      stage: "clarification",
      state: "clarification",
      reply: "What was the rate per crate?",
      draft_ids: [blocked.id],
      drafts: [{ id: blocked.id, kind: "sale", status: blocked.status, revision: blocked.revision, summary: "Sale: 12 crate Tomato to Salim" }],
      recorded: [],
      clarification: { question: "What was the rate per crate?", missing_fields: ["rate_rupees"] },
    },
  });
  await say(page, ws, "Ramesh ka tamatar barah crate Salim udhaar");
  await expect(page.getByTestId("clarification-question")).toHaveText("What was the rate per crate?");
  await expect(page.getByTestId("answer-with-mic")).toBeVisible();
  await expect(page.getByTestId("recorded")).toHaveCount(0);
  const card = page.getByTestId("job-draft");
  await expect(card.getByTestId("job-draft-status")).toHaveText("Needs your answer");
  await expect(card.getByTestId("draft-confirm")).toHaveCount(0);
  await expect(card.getByTestId("draft-cancel")).toHaveCount(0);
  await page.getByTestId("answer-with-mic").click();
  await expect(page.getByTestId("record-toggle")).toBeFocused();
  await expectNoAxeViolations(page, "question");
});

test("an owner merge is the one card that still needs Confirm, and confirming it records the merge", async ({ page }) => {
  const ws = await openSample(page);
  const a = await createAndConfirm(page, ws, "/api/parties/drafts", { display_name: `Dup ${uniqueSuffix()}`, roles: ["buyer"], description: "Shop A (fictional)" });
  const b = await createAndConfirm(page, ws, "/api/parties/drafts", { display_name: `Dup ${uniqueSuffix()}`, roles: ["buyer"], description: "Shop A again (fictional)" });
  const merge = await createDraft(page, ws, "/api/parties/merge-drafts", { source_party_id: b.receipt?.result?.party?.id, target_party_id: a.receipt?.result?.party?.id });
  await mockJob(page, {
    body: {
      stage: "drafted",
      state: "awaiting_confirmation",
      reply: "Merging two people cannot be undone, so it needs your tap.",
      draft_ids: [merge.id],
      drafts: [{ id: merge.id, kind: "party_merge", status: merge.status, revision: merge.revision, summary: "Merge" }],
      recorded: [],
    },
  });
  await say(page, ws, "Dono Dup ek hi hain, merge karo");
  const card = page.locator('[data-testid="job-draft"][data-kind="party_merge"]');
  await expect(card.getByTestId("job-draft-details")).toHaveAttribute("open", "");
  await expect(card.getByTestId("draft-confirm")).toBeEnabled();
  await expectNoAxeViolations(page, "merge card");
  await card.getByTestId("draft-confirm").click();
  await expect(card.getByTestId("job-draft-status")).toContainText("Saved");
});

test("D42: one note records several entries plus a patti; the multi-line Hindi reply keeps its line breaks", async ({ page }) => {
  const ws = await openSample(page);
  const lot = await createLot(page, ws);
  const buyerName = `Kamal ${uniqueSuffix()}`;
  const buyerDraft = await createDraft(page, ws, "/api/parties/drafts", { display_name: buyerName, roles: ["buyer"], description: "Azadpur shop (fictional)" });
  const buyerRes = (await confirmViaApi(page, ws, buyerDraft)) as { receipt: { short_ref: string; result: { party: { id: string } } } };
  const buyerId = buyerRes.receipt.result.party.id;
  const sale = await createDraft(page, ws, "/api/sales/drafts", { lot_id: lot.id, buyer_id: buyerId, quantity: "40", rate_rupees: "300", price_unit: "crate", payment_mode: "credit" });
  const saleRes = (await confirmViaApi(page, ws, sale)) as { receipt: { short_ref: string } };
  const coll = await createDraft(page, ws, "/api/collections/drafts", { party_id: buyerId, amount_paise: "500000", mode: "upi" });
  const collRes = (await confirmViaApi(page, ws, coll)) as { receipt: { short_ref: string } };
  const settle = await createDraft(page, ws, "/api/settlements/drafts", { subject: "lot", lot_id: lot.id });
  const settleRes = (await confirmViaApi(page, ws, settle)) as { receipt: { short_ref: string } };
  const doc = await api<{ id: string; serial: string; type: string; revision: number; language: string }>(page, ws, "POST", "/api/statements", { type: "lot_patti", subject_id: lot.id, language: "hi" });
  expect([200, 201]).toContain(doc.status);

  const reply = `दर्ज हो गया:\n• नया खरीदार ${buyerName}\n• बिक्री 40 क्रेट × ₹300 = ₹12,000 (उधार)\n• ₹5,000 UPI से मिले\n• लॉट का हिसाब हो गया\nपट्टी तैयार: ${doc.body.serial}`;
  await mockJob(page, {
    body: {
      stage: "drafted",
      state: "recorded",
      reply,
      drafts: [],
      draft_ids: [buyerDraft.id, sale.id, coll.id, settle.id],
      recorded: [
        { draft_id: buyerDraft.id, kind: "party_create", receipt_ref: buyerRes.receipt.short_ref, summary: `New buyer ${buyerName}`, party: buyerName, crop: null, quantity: null, unit: null, rate: null, amount_paise: null, payment_mode: null },
        { draft_id: sale.id, kind: "sale", receipt_ref: saleRes.receipt.short_ref, summary: "Sale", party: buyerName, crop: "Tomato", quantity: "40", unit: "crate", rate: "300.00", amount_paise: "1200000", payment_mode: "credit" },
        { draft_id: coll.id, kind: "collection", receipt_ref: collRes.receipt.short_ref, summary: "Money received", party: buyerName, crop: null, quantity: null, unit: null, rate: null, amount_paise: "500000", payment_mode: "upi" },
        { draft_id: settle.id, kind: "settlement", receipt_ref: settleRes.receipt.short_ref, summary: "Settlement", party: "Ramesh Kumar", crop: null, quantity: null, unit: null, rate: null, amount_paise: null, payment_mode: null },
      ],
      documents: [{ id: doc.body.id, serial: doc.body.serial, type: doc.body.type, revision: doc.body.revision, language: doc.body.language }],
    },
  });
  await say(page, ws, "Naya kharidar Kamal, Ramesh ka saara tamatar 40 crate 300 Kamal ko udhaar, Kamal ne 5000 UPI diye, lot settle karo aur patti banao");

  await expect(rows(page)).toHaveCount(4);
  await expect(rows(page).filter({ hasText: "New person" }).getByTestId("recorded-undo")).toHaveCount(0);
  await expect(rows(page).filter({ hasText: "Sale" }).getByTestId("recorded-undo")).toBeVisible();
  const replyBox = page.getByTestId("job-reply").locator("p").nth(1);
  await expect(replyBox).toHaveAttribute("lang", "hi");
  expect((await replyBox.innerText()).split("\n").length, "line breaks preserved").toBeGreaterThanOrEqual(5);
  const patti = page.getByTestId("job-documents").locator("li").first();
  await expect(patti).toContainText(doc.body.serial);
  const download = page.waitForEvent("download");
  await patti.getByRole("button", { name: "Download PDF" }).click();
  expect((await download).suggestedFilename()).toMatch(/\.pdf$/);
  await expectNoAxeViolations(page, "multi-entry note");
});
