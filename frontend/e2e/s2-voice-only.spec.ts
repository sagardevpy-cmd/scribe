import { expect, test } from "@playwright/test";
import { openSample, uniqueSuffix } from "./helpers";
import { createDraft, createLot, findParty, expectNoAxeViolations } from "./s2-helpers";

/** Any Speak entry on a read-only screen (shared SpeakButton or the views section variant). */
const SPEAK = '[data-testid="speak-button"], [data-testid^="speak-"]';

// D40 (voice-only product): manual entry routes are gone, screens are read-only with a Speak action,
// and drafts from a note are confirmed one by one from the assistant.

test("old manual-entry URLs open the assistant with the matching spoken example highlighted", async ({ page }) => {
  const ws = await openSample(page);
  const cases: [string, string][] = [
    ["sales/new", "sale"],
    ["lots/new", "arrival"],
    ["parties/new", "party"],
    ["money/collection/new", "payment"],
    ["money/payout/new", "advance"],
    ["settlements/farmer-day", "settle"],
  ];
  for (const [path, key] of cases) {
    await page.goto(`/w/${ws}/${path}`);
    await page.waitForURL(new RegExp(`/w/${ws}/assistant\\?hint=${key}$`));
    await expect(page.locator(`[data-testid="voice-example"][data-key="${key}"]`)).toHaveAttribute("aria-current", "true");
  }
  await expect(page.getByTestId("voice-examples")).toContainText("Aaj ka din band karo");
  await expect(page.getByRole("heading", { name: "Can't use the mic? Type instead" })).toBeVisible();
  await expect(page.getByRole("link", { name: /Enter a sale by hand/ })).toHaveCount(0);
});

test("read-only screens offer Speak instead of manual create buttons", async ({ page }) => {
  const ws = await openSample(page);
  const lot = await createLot(page, ws);
  const ramesh = await findParty(page, ws, "Ramesh Kumar");
  for (const path of [`lots/${lot.id}`, `parties/${ramesh.id}`, "statements"]) {
    await page.goto(`/w/${ws}/${path}`);
    await expect(page.locator(SPEAK).first()).toBeVisible();
    await expect(page.getByRole("link", { name: /New lot for|Add another delivery|Money received|Pay farmer|New advance|Settle lot|Sell from this lot/ })).toHaveCount(0);
  }
  await page.locator(SPEAK).first().click();
  await page.waitForURL(/\/assistant\?hint=patti$/);
});

test("one note with several drafts: each card confirms separately; parked items are shown (job API mocked, drafts real)", async ({ page }) => {
  const ws = await openSample(page);
  const a = await createDraft(page, ws, "/api/parties/drafts", { display_name: `Vignesh ${uniqueSuffix()}`, roles: ["buyer"], description: "Shop 7 (fictional)" });
  const b = await createDraft(page, ws, "/api/parties/drafts", { display_name: `Kishan ${uniqueSuffix()}`, roles: ["farmer"], locality: "Rampur (fictional)" });
  const jobId = "00000000-0000-4000-8000-0000000000aa";
  await page.route("**/api/messages/text", (route) =>
    route.fulfill({ status: 202, contentType: "application/json", body: JSON.stringify({ source_id: "src-1", job_id: jobId, conversation_id: "conv-1", state: "received" }) }),
  );
  await page.route(`**/api/jobs/${jobId}`, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        job_id: jobId,
        source_id: "src-1",
        conversation_id: "conv-1",
        kind: "text",
        stage: "drafted",
        state: "awaiting_confirmation",
        transcript: null,
        clarification: null,
        error: null,
        reply: "Two drafts are ready. Nothing is saved until you confirm each one.",
        draft_ids: [a.id, b.id],
        parked: [{ summary: "Sale: 10 crate to the new buyer", waiting_for: "the new buyer" }],
      }),
    }),
  );
  await page.goto(`/w/${ws}/assistant`);
  await page.getByLabel("What happened?").fill("Naya kharidar Vignesh aur naya kisaan Kishan, aur Vignesh ko 10 crate");
  await page.getByRole("button", { name: "Send", exact: true }).click();

  const cards = page.getByTestId("job-draft");
  await expect(cards).toHaveCount(2);
  await expect(page.getByTestId("job-reply")).toContainText("Two drafts are ready");
  await expect(page.getByTestId("job-parked")).toContainText("Will be created after you confirm the new buyer");
  await expect(cards.nth(0).getByTestId("job-draft-status")).toHaveText("Not saved yet");
  await expectNoAxeViolations(page, "assistant with draft cards");

  await cards.nth(0).getByTestId("draft-confirm").click();
  await expect(cards.nth(0).getByTestId("job-draft-status")).toContainText("Saved");
  await expect(cards.nth(1).getByTestId("job-draft-status")).toHaveText("Not saved yet");
  await cards.nth(1).getByTestId("draft-cancel").click();
  await expect(cards.nth(1).getByTestId("job-draft-status")).toContainText("Cancelled");
});
