import { expect, test } from "@playwright/test";
import { confirmDraft, openSample, startFarmerDraft, uniqueSuffix } from "./helpers";
import { api, createDraft } from "./s2-helpers";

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

  // D40: no lot form; create the same draft the voice pipeline creates, then review it in the UI.
  const farmers = await api<{ items: { id: string; short_ref: string }[] }>(page, workspaceId, "GET", `/api/parties?q=${encodeURIComponent(name)}`);
  const farmerId = farmers.body.items.find((p) => p.short_ref === farmerRef)!.id;
  const lotDraft = await createDraft(page, workspaceId, "/api/lots/drafts", {
    farmer_id: farmerId,
    crop: "Tomato",
    quantity: "40",
    unit: "crate",
    advance_context: { kind: "none" },
    transport_paise: "0",
  });
  await page.goto(`/w/${workspaceId}/drafts/${lotDraft.id}`);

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
