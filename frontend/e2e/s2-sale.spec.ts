import { expect, test } from "@playwright/test";
import { openSample } from "./helpers";
import { createLot, findParty, routeAvailable } from "./s2-helpers";

test("manual sale: preview, edit rate creates new version, confirm decreases stock and raises buyer due", async ({ page }) => {
  const ws = await openSample(page);
  test.skip(!(await routeAvailable(page, ws, "POST", "/api/sales/drafts")), "POST /api/sales/drafts is not deployed on this stack");
  const lot = await createLot(page, ws);
  const salim = await findParty(page, ws, "Salim Traders");

  await page.goto(`/w/${ws}/sales/new?lot=${lot.id}`);
  await expect(page.getByTestId("selected-lot")).toContainText(lot.short_ref);
  await page.getByLabel("Buyer", { exact: true }).fill("Salim");
  await page.getByTestId("buyer-option").filter({ hasText: salim.short_ref }).click();
  await page.getByLabel(/^Quantity/).fill("12");
  await page.getByLabel("Rate", { exact: true }).fill("340");
  await page.getByRole("radio", { name: /Credit/ }).check();
  await page.getByRole("button", { name: "Preview sale" }).click();
  await page.waitForURL(/\/drafts\//);

  await expect(page.getByTestId("draft-status")).toContainText("not saved");
  await expect(page.getByTestId("sale-gross")).toContainText("₹4,080.00");
  await expect(page.getByTestId("sale-stock-before")).toHaveText("40 crates");
  await expect(page.getByTestId("sale-stock-after")).toHaveText("28 crates");
  await expect(page.getByTestId("sale-buyer-due-after")).toContainText("₹4,080.00");
  await expect(page.getByText("Version 1")).toBeVisible();
  await expect(page.getByText("रमेश कुमार").first()).toBeVisible();
  const confirmBox = await page.getByRole("button", { name: "Confirm and save" }).boundingBox();
  expect(confirmBox?.height ?? 0, "confirm button touch target").toBeGreaterThanOrEqual(44);

  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await page.getByLabel("Rate", { exact: true }).fill("330");
  await page.getByRole("button", { name: "Update preview" }).click();
  await expect(page.getByText("Version 2")).toBeVisible();
  await expect(page.getByTestId("sale-gross")).toContainText("₹3,960.00");

  const confirm = page.getByRole("button", { name: "Confirm and save" });
  await expect(confirm).toBeEnabled();
  await confirm.click();
  await expect(page.getByRole("heading", { name: "Saved" })).toBeVisible();
  await expect(page.getByTestId("receipt-lot-stock")).toHaveText("28 crates");
  await expect(page.getByTestId("receipt-buyer-due")).toContainText("₹3,960.00");

  await page.reload();
  await expect(page.getByTestId("draft-status")).toHaveText("Saved");
  await page.goto(`/w/${ws}/lots/${lot.id}`);
  await expect(page.getByTestId("lot-detail-available")).toHaveText("28 crates");
});

test("manual sale form validates before any request", async ({ page }) => {
  const ws = await openSample(page);
  await page.goto(`/w/${ws}/sales/new`);
  await page.getByRole("button", { name: "Preview sale" }).click();
  await expect(page.getByText("Please fix these before continuing")).toBeVisible();
  await expect(page.locator("#sale-lot-error")).toHaveText(/Choose the lot being sold\./);
  await expect(page.locator("#sale-buyer-error")).toHaveText(/Choose the buyer\./);
  await expect(page.getByLabel("Lot", { exact: true })).toHaveAttribute("aria-describedby", /sale-lot-error/);
});
