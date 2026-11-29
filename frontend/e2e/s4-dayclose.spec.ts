import { expect, test } from "@playwright/test";
import { expectNoHorizontalOverflow, openSample, uniqueSuffix } from "./helpers";
import { apiCall, createOpenLot } from "./s4-helpers";

/** Any Speak entry on a read-only screen (shared SpeakButton or the views section variant). */
const SPEAK = '[data-testid="speak-button"], [data-testid^="speak-"]';

// D40/D41: unsold stock and day close are decided by voice and recorded by the server. The receipts are made
// through the draft + confirm API (what the server does), and the assistant shows them (job API mocked).

interface DraftLike {
  id: string;
  status: string;
  preview: { pending_drafts?: { id: string }[] };
}

test("carry forward then close the day are recorded and shown in the Recorded table; day-close page is read-only", async ({ page }) => {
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

  // D41: "bache crate kal ke liye rakho, phir aaj ka din band karo" — the server records both entries
  // (reproduced here through the confirm API) and the assistant shows them in the Recorded table.
  const carry = await apiCall<DraftLike & { revision: number; preview_hash: string }>(page, "POST", `/api/lots/${lotId}/carry/drafts`, ws, {});
  expect(carry.status, JSON.stringify(carry.body)).toBeLessThan(300);
  const carried = await apiCall<{ receipt: { short_ref: string } }>(page, "POST", `/api/drafts/${carry.body.id}/confirm`, ws, {
    revision: carry.body.revision,
    preview_hash: carry.body.preview_hash,
    idempotency_key: `e2e-carry-${carry.body.id}`,
  });
  expect(carried.status, JSON.stringify(carried.body)).toBe(200);
  const close = await apiCall<DraftLike & { revision: number; preview_hash: string }>(page, "POST", "/api/day-close/drafts", ws, {});
  expect(close.status, JSON.stringify(close.body)).toBeLessThan(300);
  const closed = await apiCall<{ receipt: { short_ref: string } }>(page, "POST", `/api/drafts/${close.body.id}/confirm`, ws, {
    revision: close.body.revision,
    preview_hash: close.body.preview_hash,
    idempotency_key: `e2e-close-${close.body.id}`,
  });
  expect(closed.status, JSON.stringify(closed.body)).toBe(200);

  const jobId = "00000000-0000-4000-8000-0000000000dc";
  await page.route("**/api/messages/text", (route) =>
    route.fulfill({ status: 202, contentType: "application/json", body: JSON.stringify({ source_id: "src-dc", job_id: jobId, conversation_id: "conv-dc", state: "received" }) }),
  );
  await page.route(`**/api/jobs/${jobId}`, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        job_id: jobId, source_id: "src-dc", conversation_id: "conv-dc", kind: "text", stage: "recorded", state: "recorded", transcript: null, clarification: null, error: null,
        reply: "Recorded 2 entries.", drafts: [], draft_ids: [carry.body.id, close.body.id],
        recorded: [
          { draft_id: carry.body.id, kind: "lot_carry", receipt_ref: carried.body.receipt.short_ref, summary: `Carry forward ${lotRef}` },
          { draft_id: close.body.id, kind: "day_close", receipt_ref: closed.body.receipt.short_ref, summary: "Day closed" },
        ],
      }),
    }),
  );
  await page.goto(`/w/${ws}/assistant`);
  await page.getByLabel("What happened?").fill(`${lotRef} ke bache crate kal ke liye rakho, phir aaj ka din band karo`);
  await page.getByRole("button", { name: "Send", exact: true }).click();
  const table = page.getByTestId("recorded");
  await expect(table).toBeVisible();
  await expect(table.locator('[data-testid="recorded-row"], [data-testid="recorded-card"]')).toHaveCount(2);
  await expect(table).toContainText("Carry forward");
  await expect(table).toContainText("Close the day");
  await expect(page.getByTestId("draft-confirm")).toHaveCount(0);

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
