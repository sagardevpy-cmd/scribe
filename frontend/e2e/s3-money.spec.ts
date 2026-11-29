import { expect, test } from "@playwright/test";
import { expectNoHorizontalOverflow, openSample } from "./helpers";
import { api, createLot, expectNoAxeViolations, findParty, routeAvailable, saleViaApi } from "./s2-helpers";

test("collection: FIFO allocation preview, excess kept as buyer credit, confirm clears due", async ({ page }) => {
  const ws = await openSample(page);
  test.skip(!(await routeAvailable(page, ws, "POST", "/api/collections/drafts")), "POST /api/collections/drafts is not deployed on this stack");
  const lot = await createLot(page, ws);
  const salim = await findParty(page, ws, "Salim Traders");
  await saleViaApi(page, ws, lot.id, salim.id, "12", "340");

  await page.goto(`/w/${ws}/parties/${salim.id}`);
  await page.getByRole("link", { name: "Money received" }).click();
  await expect(page.getByTestId("selected-buyer")).toContainText(salim.short_ref);
  await page.getByLabel("Amount", { exact: true }).fill("5000");
  await page.getByRole("radio", { name: "Cash" }).check();
  await page.getByRole("button", { name: "Preview collection" }).click();
  await page.waitForURL(/\/drafts\//);

  await expect(page.getByTestId("allocation-row")).toHaveCount(1);
  await expect(page.getByTestId("allocation-row").first()).toContainText("₹4,080.00");
  await expect(page.getByTestId("collection-unapplied")).toContainText("₹920.00");
  await expect(page.getByTestId("collection-buyer-due-after")).toContainText("₹0.00");
  await expectNoAxeViolations(page, "collection preview");

  await page.getByRole("button", { name: "Confirm and save" }).click();
  await expect(page.getByRole("heading", { name: "Saved" })).toBeVisible();
  await expect(page.getByTestId("receipt-buyer-due")).toContainText("₹0.00");

  await page.goto(`/w/${ws}/parties/${salim.id}`);
  await expect(page.getByTestId("party-ledger")).toBeVisible();
  await expect(page.getByTestId("ledger-entry").first()).toBeVisible();
});

test("settlement on golden-like data: gross 13,220, fee 793, labour 200; then lot patti PDF", async ({ page }) => {
  const ws = await openSample(page);
  test.skip(!(await routeAvailable(page, ws, "POST", "/api/settlements/drafts")), "POST /api/settlements/drafts is not deployed on this stack");
  const lot = await createLot(page, ws);
  const salim = await findParty(page, ws, "Salim Traders");
  await saleViaApi(page, ws, lot.id, salim.id, "12", "340");
  await saleViaApi(page, ws, lot.id, salim.id, "18", "330", "cash");
  await saleViaApi(page, ws, lot.id, salim.id, "10", "320");

  await page.goto(`/w/${ws}/lots/${lot.id}`);
  await expect(page.getByTestId("lot-detail-available")).toHaveText("0 crates");
  await page.getByRole("link", { name: "Settle lot" }).click();
  await page.getByRole("button", { name: "Preview settlement" }).click();
  await page.waitForURL(/\/drafts\//);
  await expect(page.getByTestId("settlement-gross_paise")).toContainText("₹13,220.00");
  await expect(page.getByTestId("settlement-farmer_fee_paise")).toContainText("₹793.00");
  await expect(page.getByTestId("settlement-labour_paise")).toContainText("₹200.00");
  await expect(page.getByTestId("settlement-net_paise")).toContainText("₹12,227.00");
  await expectNoAxeViolations(page, "settlement preview");
  await page.getByRole("button", { name: "Confirm and save" }).click();
  await expect(page.getByRole("heading", { name: "Saved" })).toBeVisible();

  test.skip(!(await routeAvailable(page, ws, "GET", "/api/documents")), "Documents API is not deployed on this stack");
  await page.getByRole("link", { name: "Issue lot patti" }).click();
  await expect(page.getByRole("radio", { name: "Lot patti" })).toBeChecked();
  await page.getByLabel("Language").selectOption("hi");
  await page.getByRole("button", { name: "Issue statement" }).click();
  await expect(page.getByTestId("issued-document")).toContainText("version 1");

  const docs = await api<{ items: { id: string; language: string }[] }>(page, ws, "GET", `/api/documents?subject_id=${lot.id}`);
  expect(docs.status).toBe(200);
  const doc = docs.body.items[0];
  expect(doc, "issued document listed").toBeTruthy();
  const pdf = await page.request.get(`/api/documents/${doc!.id}/pdf?language=hi`, { headers: { "X-Workspace-Id": ws } });
  expect(pdf.status()).toBe(200);
  expect(pdf.headers()["content-type"]).toContain("application/pdf");
  expect((await pdf.body()).subarray(0, 5).toString()).toBe("%PDF-");

  const download = page.waitForEvent("download");
  await page.getByTestId("issued-document").getByTestId("download-pdf").click();
  expect((await download).suggestedFilename()).toMatch(/\.pdf$/);

  // Optional farmer delivery: only offered when WhatsApp is switched on (D39: off by default).
  const cfg = await page.evaluate(
    async () => (await (await fetch("/api/config")).json()) as { whatsapp?: { enabled?: boolean }; providers: { whatsapp: { configured: boolean; enabled?: boolean } } },
  );
  if ((cfg.whatsapp?.enabled ?? cfg.providers.whatsapp.enabled) !== true) {
    await expect(page.getByTestId("issued-document").getByRole("button", { name: "Send to farmer on WhatsApp" })).toHaveCount(0);
    return;
  }
  await page.getByTestId("issued-document").getByRole("button", { name: "Send to farmer on WhatsApp" }).click();
  await page.getByLabel("Farmer's WhatsApp number").fill("+919812345678");
  await page.getByTestId("delivery-preview").click();
  await page.waitForURL(/\/drafts\//);
  await expect(page.getByRole("heading", { level: 1, name: "Check statement delivery" })).toBeVisible();
  await expect(page.getByTestId("delivery-destination")).not.toContainText("9812345678");
  if (!cfg.providers.whatsapp.configured) {
    await expect(page.getByTestId("delivery-not-configured")).toBeVisible();
    await expect(page.getByTestId("delivery-eligible")).toHaveText("No");
    await expect(page.getByRole("button", { name: "Confirm and save" })).toBeDisabled();
    await expect(page.getByText("Sending on WhatsApp isn't available right now, so this cannot be confirmed.")).toBeVisible();
  } else {
    await expect(page.getByTestId("delivery-eligible")).toHaveText("Yes");
  }
  await expectNoAxeViolations(page, "delivery draft preview");
  await page.getByRole("button", { name: "Cancel draft" }).click();
  await expect(page.getByTestId("draft-status")).toContainText("Cancelled");
});

test("farmer-day settlement from party detail previews the day's sales and confirms", async ({ page }) => {
  const ws = await openSample(page);
  test.skip(!(await routeAvailable(page, ws, "POST", "/api/settlements/drafts")), "POST /api/settlements/drafts is not deployed on this stack");
  const lot = await createLot(page, ws, "Suresh Patel", "20");
  const salim = await findParty(page, ws, "Salim Traders");
  const suresh = await findParty(page, ws, "Suresh Patel");
  await saleViaApi(page, ws, lot.id, salim.id, "12", "340");

  await page.goto(`/w/${ws}/parties/${suresh.id}`);
  await page.getByRole("link", { name: "Settle for a day" }).click();
  await expect(page.getByTestId("selected-farmer")).toContainText(suresh.short_ref);
  await page.getByRole("button", { name: "Preview settlement" }).click();
  await page.waitForURL(/\/drafts\//);
  await expect(page.getByRole("heading", { level: 2, name: /farmer's day/ })).toBeVisible();
  await expect(page.getByTestId("settlement-gross_paise")).toContainText("₹4,080.00");
  await expectNoAxeViolations(page, "farmer-day settlement preview");
  await page.getByRole("button", { name: "Confirm and save" }).click();
  await expect(page.getByRole("heading", { name: "Saved" })).toBeVisible();
});

test("new slice 2/3 screens have no axe violations and no horizontal overflow", async ({ page }) => {
  const ws = await openSample(page);
  for (const path of ["assistant", "sales/new", "money", "settlements/farmer-day", "money/collection/new", "money/payout/new", "money/advance/new", "money/cost/new", "statements", "reports"]) {
    await page.goto(`/w/${ws}/${path}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.waitForLoadState("networkidle");
    await expectNoAxeViolations(page, path);
    await expectNoHorizontalOverflow(page);
  }
});
