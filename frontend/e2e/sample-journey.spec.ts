import { expect, test } from "@playwright/test";
import { confirmDraft, fillIfVisible, openSample, startFarmerDraft, uniqueSuffix } from "./helpers";

interface LotItem {
  farmer: { short_ref: string };
  available_quantity: string;
}

test("sample workspace: party ambiguity, lot draft leaves stock unchanged, confirm, persists after reload", async ({ page }) => {
  const workspaceId = await openSample(page);
  const name = `Ramesh E2E ${uniqueSuffix()}`;
  const locality = "Baldi gaon";

  await startFarmerDraft(page, workspaceId, { name, locality, script: "रमेश" });
  await expect(page.getByTestId("draft-status")).toContainText("not saved");
  await confirmDraft(page);
  const farmerLink = page.getByRole("link", { name: new RegExp(`${name}.*F-`) }).first();
  const farmerRef = ((await farmerLink.textContent()) ?? "").match(/F-\d+/)?.[0];
  expect(farmerRef, "receipt shows the new farmer reference").toBeTruthy();

  await startFarmerDraft(page, workspaceId, { name });
  await expect(page.getByRole("heading", { name: "Is this one of these people?" })).toBeVisible();
  const candidate = page.getByTestId("candidate").filter({ hasText: locality });
  await expect(candidate).toContainText(farmerRef!);
  await expect(page.getByRole("button", { name: "Confirm and save" })).toBeDisabled();
  await page.getByRole("button", { name: "No — create a new person" }).click();
  await expect(page.getByTestId("missing-fields")).toContainText("Village or locality");
  await expect(page.getByRole("button", { name: "Confirm and save" })).toBeDisabled();
  await page.getByRole("button", { name: "Cancel draft" }).click();
  await expect(page.getByTestId("draft-status")).toContainText("Cancelled");

  await page.goto(`/w/${workspaceId}/lots/new`);
  await page.getByLabel("Farmer", { exact: true }).fill(name);
  const option = page.getByTestId("farmer-option").filter({ hasText: farmerRef! });
  await expect(option).toContainText(locality);
  await option.click();
  await expect(page.getByTestId("selected-farmer")).toContainText(farmerRef!);
  await page.getByLabel("Crop").fill("Tomato");
  await page.getByLabel("Unit").selectOption("crate");
  await page.getByLabel("Quantity").fill("40");
  await page.getByRole("radio", { name: "No advance" }).check();
  await fillIfVisible(page, /^Transport amount for this lot/, "0");
  await fillIfVisible(page, /^Labour amount for this lot/, "0");
  await page.getByRole("button", { name: "Preview" }).click();
  await page.waitForURL(/\/drafts\//);

  await expect(page.getByTestId("stock-before")).toHaveText("0 crates");
  await expect(page.getByTestId("stock-after")).toHaveText("40 crates");
  await expect(page.getByTestId("draft-expiry")).toContainText("valid until");

  const lotsBefore = await page.evaluate(async (ws) => {
    const res = await fetch("/api/lots", { headers: { "X-Workspace-Id": ws }, credentials: "include" });
    return ((await res.json()) as { items: LotItem[] }).items;
  }, workspaceId);
  expect(lotsBefore.filter((l) => l.farmer.short_ref === farmerRef)).toHaveLength(0);

  await confirmDraft(page);
  await expect(page.getByTestId("receipt-available")).toContainText("40 crates available");

  await page.getByRole("link", { name: /^Open lot / }).click();
  await expect(page.getByTestId("lot-detail-available")).toHaveText("40 crates");
  await page.reload();
  await expect(page.getByTestId("lot-detail-available")).toHaveText("40 crates");
  await expect(page.getByTestId("sample-banner")).toBeVisible();
});
