import { expect, test } from "@playwright/test";
import { expectNoHorizontalOverflow, openSample, uniqueSuffix } from "./helpers";
import { apiCall, createOpenLot } from "./s4-helpers";

/** Any Speak entry on a read-only screen (shared SpeakButton or the views section variant). */
const SPEAK = '[data-testid="speak-button"], [data-testid^="speak-"]';

// D40: unsold stock and day close are decided by voice. The drafts the voice pipeline would create are made
// through the draft API, shown on the assistant as cards (job API mocked), and confirmed with the card's Confirm tap.

interface DraftLike {
  id: string;
  status: string;
  preview: { pending_drafts?: { id: string }[] };
}

test("carry forward then close the day, both confirmed from assistant cards; day-close page is read-only", async ({ page }) => {
  const ws = await openSample(page);
  const { lotId, lotRef } = await createOpenLot(page, ws, uniqueSuffix());

  const pre = await apiCall<DraftLike>(page, "POST", "/api/day-close/drafts", ws, {});
  expect(pre.status).toBeLessThan(300);
  for (const d of pre.body.preview.pending_drafts ?? []) await apiCall(page, "POST", `/api/drafts/${d.id}/cancel`, ws);
  await apiCall(page, "POST", `/api/drafts/${pre.body.id}/cancel`, ws);

  await page.goto(`/w/${ws}/day-close`);
  await expect(page.getByRole("heading", { name: "Close the day", level: 1 })).toBeVisible();
  await expect(page.getByTestId("day-open")).toBeVisible();
  await expect(page.getByRole("button", { name: /Review today's work|Close day/ })).toHaveCount(0);
  await expect(page.locator(SPEAK).first()).toBeVisible();
  await expectNoHorizontalOverflow(page);

  // "Ramesh ke bache crate kal ke liye rakho"
  const carry = await apiCall<DraftLike>(page, "POST", `/api/lots/${lotId}/carry/drafts`, ws, {});
  expect(carry.status, JSON.stringify(carry.body)).toBeLessThan(300);
  const draftIds = [carry.body.id];
  const jobId = "00000000-0000-4000-8000-0000000000dc";
  await page.route("**/api/messages/text", (route) =>
    route.fulfill({ status: 202, contentType: "application/json", body: JSON.stringify({ source_id: "src-dc", job_id: jobId, conversation_id: "conv-dc", state: "received" }) }),
  );
  await page.route(`**/api/jobs/${jobId}`, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ job_id: jobId, source_id: "src-dc", conversation_id: "conv-dc", kind: "text", stage: "drafted", state: "awaiting_confirmation", transcript: null, clarification: null, error: null, reply: null, draft_ids: [...draftIds] }),
    }),
  );

  await page.goto(`/w/${ws}/assistant`);
  await page.getByLabel("What happened?").fill(`${lotRef} ke bache crate kal ke liye rakho, phir aaj ka din band karo`);
  await page.getByRole("button", { name: "Send", exact: true }).click();
  const carryCard = page.locator('[data-testid="job-draft"][data-kind="lot_carry"]');
  await expect(carryCard).toBeVisible();
  await carryCard.getByTestId("draft-confirm").click();
  await expect(carryCard.getByTestId("job-draft-status")).toContainText("Saved");

  // "aaj ka din band karo" — appears on the same note after the carry is confirmed.
  const close = await apiCall<DraftLike>(page, "POST", "/api/day-close/drafts", ws, {});
  expect(close.status, JSON.stringify(close.body)).toBeLessThan(300);
  draftIds.push(close.body.id);
  const closeCard = page.locator('[data-testid="job-draft"][data-kind="day_close"]');
  await expect(closeCard).toBeVisible({ timeout: 15_000 });
  await expect(closeCard.getByTestId("job-draft-details")).toHaveAttribute("open", "");
  await closeCard.getByTestId("draft-confirm").click();
  await expect(closeCard.getByTestId("job-draft-status")).toContainText("Saved");

  await page.goto(`/w/${ws}/day-close`);
  await expect(page.getByTestId("day-closed")).toBeVisible();
  await page.reload();
  await expect(page.getByTestId("day-closed")).toBeVisible();
  await expect(page.getByTestId("day-closed-banner")).toContainText("is closed");

  const replay = await apiCall<{ error?: { code: string } }>(page, "POST", "/api/day-close/drafts", ws, {});
  expect(replay.status).toBe(409);
});

test("lot detail has no carry / return / close forms; it points to Speak", async ({ page }) => {
  const ws = await openSample(page);
  const { lotId, lotRef } = await createOpenLot(page, ws, uniqueSuffix());
  await page.goto(`/w/${ws}/lots/${lotId}`);
  await expect(page.getByTestId(`lot-actions-${lotRef}`)).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Carry forward|Return stock|Close lot/ })).toHaveCount(0);
  await expect(page.locator(SPEAK).first()).toBeVisible();
  await expectNoHorizontalOverflow(page);
});
