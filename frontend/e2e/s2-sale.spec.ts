import { expect, test } from "@playwright/test";
import { openSample } from "./helpers";
import { api, createDraft, createLot, findParty, routeAvailable } from "./s2-helpers";

/** Any Speak entry on a read-only screen (shared SpeakButton or the views section variant). */
const SPEAK = '[data-testid="speak-button"], [data-testid^="speak-"]';

// D40: a sale starts from voice. The draft is created through the same API the voice pipeline uses,
// a spoken correction is a PATCH to a new revision, and the user confirms on the draft page.
test("sale draft: preview, a correction makes a new version, confirm decreases stock and raises buyer due", async ({ page }) => {
  const ws = await openSample(page);
  test.skip(!(await routeAvailable(page, ws, "POST", "/api/sales/drafts")), "POST /api/sales/drafts is not deployed on this stack");
  const lot = await createLot(page, ws);
  const salim = await findParty(page, ws, "Salim Traders");
  const draft = await createDraft(page, ws, "/api/sales/drafts", {
    lot_id: lot.id,
    buyer_id: salim.id,
    quantity: "12",
    rate_rupees: "340",
    price_unit: "crate",
    payment_mode: "credit",
  });

  await page.goto(`/w/${ws}/drafts/${draft.id}`);
  await expect(page.getByTestId("draft-status")).toContainText("not saved");
  await expect(page.getByTestId("sale-gross")).toContainText("₹4,080.00");
  await expect(page.getByTestId("sale-stock-before")).toHaveText("40 crates");
  await expect(page.getByTestId("sale-stock-after")).toHaveText("28 crates");
  await expect(page.getByTestId("sale-buyer-due-after")).toContainText("₹4,080.00");
  await expect(page.getByText("Version 1")).toBeVisible();
  await expect(page.getByTestId("voice-correction-hint")).toContainText("rate teen sau tees");
  await expect(page.getByLabel("Rate", { exact: true })).toHaveCount(0);
  await expect(page.getByText("रमेश कुमार").first()).toBeVisible();
  const confirmBox = await page.getByRole("button", { name: "Confirm and save" }).boundingBox();
  expect(confirmBox?.height ?? 0, "confirm button touch target").toBeGreaterThanOrEqual(44);

  const patched = await api<{ revision: number }>(page, ws, "PATCH", `/api/drafts/${draft.id}`, { expected_revision: draft.revision, patch: { rate_rupees: "330" } });
  expect(patched.status).toBe(200);
  await page.reload();
  await expect(page.getByText("Version 2")).toBeVisible();
  await expect(page.getByTestId("sale-gross")).toContainText("₹3,960.00");

  const confirm = page.getByRole("button", { name: "Confirm and save" });
  await expect(confirm).toBeEnabled();
  await confirm.click();
  await expect(page.getByRole("heading", { name: "Saved" })).toBeVisible();
  await expect(page.getByTestId("receipt-lot-stock")).toHaveText("28 crates");
  await expect(page.getByTestId("receipt-buyer-due")).toContainText("₹3,960.00");

  await page.goto(`/w/${ws}/lots/${lot.id}`);
  await expect(page.getByTestId("lot-detail-available")).toHaveText("28 crates");
  await expect(page.locator(SPEAK).first()).toBeVisible();
});
