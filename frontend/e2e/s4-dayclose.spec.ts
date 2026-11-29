import { expect, test } from "@playwright/test";
import { expectNoHorizontalOverflow, openSample, uniqueSuffix } from "./helpers";
import { apiCall, createOpenLot } from "./s4-helpers";

interface DayClosePreview {
  pending_drafts?: { id: string }[];
}

test("day close in the sample workspace: open lot -> carry forward -> close day -> closed state", async ({ page }) => {
  const ws = await openSample(page);
  const { lotRef } = await createOpenLot(page, ws, uniqueSuffix());

  const pre = await apiCall<{ preview: DayClosePreview }>(page, "POST", "/api/day-close/drafts", ws, {});
  expect(pre.status).toBeLessThan(300);
  for (const d of pre.body.preview.pending_drafts ?? []) await apiCall(page, "POST", `/api/drafts/${d.id}/cancel`, ws);

  await page.goto(`/w/${ws}/day-close`);
  await expect(page.getByRole("heading", { name: "Close the day", level: 1 })).toBeVisible();
  await page.getByRole("button", { name: "Review today's work" }).click();

  const closeBtn = page.getByRole("button", { name: "Close day", exact: true });
  await expect(closeBtn).toBeDisabled();
  const ourLot = page.getByTestId("dc-lot").filter({ hasText: lotRef });
  await expect(ourLot).toContainText("Needs a decision");
  await expectNoHorizontalOverflow(page);

  const review = page.getByTestId("dc-review");
  for (let i = 0; i < 20; i += 1) {
    await expect(review).toHaveAttribute("aria-busy", "false");
    const undecided = page.getByTestId("dc-lot").filter({ hasText: "Needs a decision" });
    if ((await undecided.count()) === 0) break;
    const lot = undecided.first();
    const ref = await lot.getAttribute("data-lot-ref");
    await lot.getByRole("button", { name: "Carry forward" }).click();
    const confirm = page.getByRole("button", { name: "Confirm carry forward" });
    await expect(confirm).toBeEnabled();
    await confirm.click();
    // Saving a disposition re-checks the day automatically; wait for that lot's refreshed state.
    await expect(page.locator(`[data-testid="dc-lot"][data-lot-ref="${ref}"]`)).toContainText("Carry forward chosen");
  }
  await expect(review).toHaveAttribute("aria-busy", "false");

  await expect(page.getByTestId("dc-lot").filter({ hasText: lotRef })).toContainText("Carry forward chosen");
  await expect(closeBtn).toBeEnabled();
  await closeBtn.click();
  await expect(page.getByTestId("day-closed")).toBeVisible();

  await page.reload();
  await expect(page.getByTestId("day-closed")).toBeVisible();
  await expect(page.getByTestId("day-closed-banner")).toContainText("is closed");

  const replay = await apiCall<{ error?: { code: string } }>(page, "POST", "/api/day-close/drafts", ws, {});
  expect(replay.status).toBe(409);
});

test("lot detail offers carry / return / close actions that create drafts without saving", async ({ page }) => {
  const ws = await openSample(page);
  const { lotId, lotRef } = await createOpenLot(page, ws, uniqueSuffix());
  await page.goto(`/w/${ws}/lots/${lotId}`);
  const actions = page.getByTestId(`lot-actions-${lotRef}`);
  await actions.getByRole("button", { name: "Return stock" }).click();
  await page.getByLabel(/Quantity going back/).fill("999");
  await page.getByRole("button", { name: "Preview return" }).click();
  await expect(page.getByText(/Only .* is available/)).toBeVisible();
  await actions.getByRole("button", { name: "Carry forward" }).click();
  await expect(page.getByText("Draft · not saved yet")).toBeVisible();
  await page.getByRole("button", { name: "Cancel draft" }).click();
  await expect(page.getByTestId(`lot-actions-${lotRef}`)).toBeVisible();
  await expectNoHorizontalOverflow(page);
});
