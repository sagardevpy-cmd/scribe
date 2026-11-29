import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";
import { openSample, uniqueSuffix } from "./helpers";
import { api, createDraft, expectNoAxeViolations, findParty } from "./s2-helpers";
import { createAndConfirm } from "./s4-helpers";

// Voice-flow displays from s2-voice's job shape (parked[], documents[], transport question, correction/merge cards).
// The job API is MOCKED (no model call); every draft and document shown is REAL and created through the API.

type JobBody = Record<string, unknown>;

async function mockJob(page: Page, state: { body: JobBody }): Promise<void> {
  const jobId = "00000000-0000-4000-8000-0000000000d1";
  await page.route("**/api/messages/text", (route) =>
    route.fulfill({ status: 202, contentType: "application/json", body: JSON.stringify({ source_id: "src-d1", job_id: jobId, conversation_id: "conv-d1", state: "received" }) }),
  );
  await page.route(`**/api/jobs/${jobId}`, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ job_id: jobId, source_id: "src-d1", conversation_id: "conv-d1", kind: "text", transcript: null, clarification: null, error: null, ...state.body }),
    }),
  );
}

async function sendNote(page: Page, ws: string, text: string): Promise<void> {
  await page.goto(`/w/${ws}/assistant`);
  await page.getByLabel("What happened?").fill(text);
  await page.getByRole("button", { name: "Send", exact: true }).click();
}

test("a parked arrival shows as Waiting, then becomes a real card after the new farmer is confirmed", async ({ page }) => {
  const ws = await openSample(page);
  const name = `Vighnesh ${uniqueSuffix()}`;
  const party = await createDraft(page, ws, "/api/parties/drafts", { display_name: name, roles: ["farmer"], locality: "Baldi (fictional)" });
  const state: { body: JobBody } = {
    body: {
      stage: "drafted",
      state: "awaiting_confirmation",
      reply: `1 draft ready (not saved yet): New farmer ${name}.`,
      drafts: [{ id: party.id, kind: "party_create", status: "awaiting_confirmation", revision: party.revision, summary: `New farmer ${name}` }],
      draft_ids: [party.id],
      parked: [{ kind: "lot_intake", summary: `After you confirm the new farmer ${name}, this draft is created automatically: Arrival 20 crate Tomato from ${name}.`, waiting_for_draft_id: party.id }],
    },
  };
  await mockJob(page, state);
  await sendNote(page, ws, `Naya kisaan ${name}, 20 crate tamatar laya`);

  await expect(page.getByTestId("job-parked")).toContainText("Waiting · not created yet");
  await expect(page.getByTestId("job-parked")).toContainText(`Arrival 20 crate Tomato from ${name}`);
  const partyCard = page.locator('[data-testid="job-draft"][data-kind="party_create"]');
  await partyCard.getByTestId("draft-confirm").click();
  await expect(partyCard.getByTestId("job-draft-status")).toContainText("Saved");

  // The backend now creates the parked arrival for the confirmed farmer; the card refetch must pick it up.
  const farmer = await findParty(page, ws, name);
  const lot = await createDraft(page, ws, "/api/lots/drafts", { farmer_id: farmer.id, crop: "Tomato", quantity: "20", unit: "crate", advance_context: { kind: "none" }, transport_paise: "0" });
  state.body = { ...state.body, draft_ids: [party.id, lot.id], drafts: [...(state.body["drafts"] as unknown[]), { id: lot.id, kind: "lot_intake", status: "awaiting_confirmation", revision: lot.revision, summary: "Arrival" }], parked: [] };

  const lotCard = page.locator('[data-testid="job-draft"][data-kind="lot_intake"]');
  await expect(lotCard).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId("job-parked")).toHaveCount(0);
  await expect(lotCard.getByTestId("job-draft-status")).toHaveText("Not saved yet");
  await lotCard.getByTestId("draft-confirm").click();
  await expect(lotCard.getByTestId("job-draft-status")).toContainText("Saved");
});

test("an issued statement from a note shows with a working Download PDF", async ({ page }) => {
  const ws = await openSample(page);
  const salim = await findParty(page, ws, "Salim Traders");
  const issued = await api<{ id: string; serial: string; type: string; revision: number; language: string }>(page, ws, "POST", "/api/statements", { type: "buyer_statement", subject_id: salim.id, language: "hi" });
  expect([200, 201], JSON.stringify(issued.body)).toContain(issued.status);
  const doc = issued.body;
  await mockJob(page, {
    body: {
      stage: "answered",
      state: "answered",
      reply: `Buyer statement ready: ${doc.serial} (revision ${doc.revision}). No money was posted.`,
      drafts: [],
      draft_ids: [],
      documents: [{ id: doc.id, serial: doc.serial, type: doc.type, revision: doc.revision, language: doc.language }],
    },
  });
  await sendNote(page, ws, "Salim ka statement banao");
  await expect(page.getByTestId("job-reply")).toContainText("No money was posted");
  const row = page.getByTestId("job-documents").locator("li").first();
  await expect(row).toContainText(doc.serial);
  await expect(row).toContainText(`version ${doc.revision}`);
  const download = page.waitForEvent("download");
  await row.getByRole("button", { name: "Download PDF" }).click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(/\.pdf$/);
  const saved = await file.path();
  expect(readFileSync(saved).subarray(0, 5).toString(), "downloaded file is a PDF").toBe("%PDF-");
  await expect(page.getByTestId("job-timeline").first().getByText("Answered")).toBeVisible();
});

test("one transport question for several lots shows the waiting lots as chips, not choice buttons", async ({ page }) => {
  const ws = await openSample(page);
  await mockJob(page, {
    body: {
      stage: "clarification",
      state: "clarification",
      reply: "Transport charge for Ramesh, Vighnesh lots? (₹ each, or say 0)",
      drafts: [],
      draft_ids: [],
      clarification: {
        question: "Transport charge for Ramesh, Vighnesh lots? (₹ each, or say 0)",
        missing_fields: ["transport_paise"],
        candidates: { transport_lots: [{ ref: null, farmer: "Ramesh" }, { ref: null, farmer: "Vighnesh", parked: true }] },
      },
    },
  });
  await sendNote(page, ws, "Ramesh aur Vighnesh ke lot aaye");
  const chips = page.getByTestId("transport-lots");
  await expect(chips).toContainText("Ramesh");
  await expect(chips).toContainText("Vighnesh (waiting)");
  await expect(page.getByTestId("clarification-choice")).toHaveCount(0);
  await expect(page.getByLabel("Your answer")).toBeVisible();
  await expectNoAxeViolations(page, "transport question");
});

test("correction and merge cards show their impact preview open, with Confirm and Cancel", async ({ page }) => {
  const ws = await openSample(page);
  const salim = await findParty(page, ws, "Salim Traders");
  const opening = await createAndConfirm(page, ws, "/api/opening-balances/drafts", {
    party_id: salim.id,
    kind: "buyer_receivable",
    amount_paise: "650000",
    effective_date: new Date().toISOString().slice(0, 10),
    source_note: "Old khata (fictional)",
  });
  const receiptId = (opening.receipt as { id?: string } | null | undefined)?.id;
  expect(receiptId, "opening balance receipt id").toBeTruthy();
  const amendment = await createDraft(page, ws, "/api/amendments/drafts", { target_id: receiptId, action: "reverse", reason: "Entered twice (fictional)" });

  const a = await createAndConfirm(page, ws, "/api/parties/drafts", { display_name: `Dup Buyer ${uniqueSuffix()}`, roles: ["buyer"], description: "Shop A (fictional)" });
  const b = await createAndConfirm(page, ws, "/api/parties/drafts", { display_name: `Dup Buyer ${uniqueSuffix()}`, roles: ["buyer"], description: "Shop A, same person (fictional)" });
  const merge = await createDraft(page, ws, "/api/parties/merge-drafts", { source_party_id: b.receipt?.result?.party?.id, target_party_id: a.receipt?.result?.party?.id });

  await mockJob(page, {
    body: {
      stage: "drafted",
      state: "awaiting_confirmation",
      reply: "2 drafts ready (not saved yet): a correction and a merge.",
      draft_ids: [amendment.id, merge.id],
      drafts: [
        { id: amendment.id, kind: "amendment", status: amendment.status, revision: amendment.revision, summary: "Correction" },
        { id: merge.id, kind: "party_merge", status: merge.status, revision: merge.revision, summary: "Merge" },
      ],
    },
  });
  await sendNote(page, ws, "Salim ka purana baaki do baar likha gaya, hata do; aur dono Dup Buyer ek hi hain");

  for (const kind of ["amendment", "party_merge"]) {
    const card = page.locator(`[data-testid="job-draft"][data-kind="${kind}"]`);
    await expect(card).toBeVisible();
    await expect(card.getByTestId("job-draft-kind")).toHaveText(kind === "amendment" ? "Correction" : "Merge");
    await expect(card.getByTestId("job-draft-details")).toHaveAttribute("open", "");
    await expect(card.getByText("Impact preview")).toBeVisible();
    await expect(card.getByTestId("draft-confirm")).toBeVisible();
    await expect(card.getByTestId("draft-cancel")).toBeVisible();
  }
  await expectNoAxeViolations(page, "correction and merge cards");
  const mergeCard = page.locator('[data-testid="job-draft"][data-kind="party_merge"]');
  await mergeCard.getByTestId("draft-cancel").click();
  await expect(mergeCard.getByTestId("job-draft-status")).toContainText("Cancelled");
});
