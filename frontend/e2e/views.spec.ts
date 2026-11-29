import { expect, test, type Page } from "@playwright/test";
import { expectNoHorizontalOverflow, openSample } from "./helpers";
import { api, confirmViaApi, createDraft, createLot, expectNoAxeViolations, findParty, saleViaApi } from "./s2-helpers";

// D40: every section except Speak is read-only. Data is set up through the API (real backend + PostgreSQL), never through forms.

function todayKolkata(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date());
}

async function activityAvailable(page: Page, ws: string): Promise<boolean> {
  const r = await api(page, ws, "GET", `/api/workspaces/${ws}/activity?date=${todayKolkata()}`);
  return r.status === 200;
}

/** Inputs a read-only section may have: search boxes and the date picker. Anything else would be manual entry. */
async function expectNoEntryFields(page: Page, label: string): Promise<void> {
  const main = page.locator("main");
  const fields = main.locator('input:not([type="search"]):not([type="date"]), textarea, select');
  await expect(fields, `${label} has manual entry fields`).toHaveCount(0);
  await expect(main.getByRole("button", { name: /^(save|preview|confirm|submit)/i }), `${label} has a save/preview button`).toHaveCount(0);
}

test("Today tells the day from the first arrival, and a new record shows up without a reload", async ({ page }) => {
  const ws = await openSample(page);
  const lot = await createLot(page, ws, "Ramesh Kumar", "40");

  await page.goto(`/w/${ws}`);
  await expect(page.getByTestId("home-speak")).toBeVisible();
  const arrivals = page.getByTestId("story-arrival");
  await expect(arrivals).toContainText("Ramesh Kumar brought 40 crates Tomato");
  await expect(arrivals).toContainText(`Lot ${lot.short_ref}`);
  await expect(page.getByTestId("total-arrivals")).not.toContainText("0 lots");

  test.skip(!(await activityAvailable(page, ws)), "GET /api/workspaces/{id}/activity is not deployed on this stack");

  const salim = await findParty(page, ws, "Salim Traders");
  // Confirmed elsewhere (the API stands in for the Speak card); the open page must pick it up by polling.
  await saleViaApi(page, ws, lot.id, salim.id, "12", "340");
  const sales = page.getByTestId("story-sale");
  await expect(sales).toContainText("Salim Traders bought 12 crates Tomato", { timeout: 15_000 });
  await expect(sales).toContainText("₹4,080.00");
  await expect(page.getByTestId("total-sales")).toContainText("₹4,080.00");

  const order = await page.getByTestId("day-timeline").locator("[data-testid^=story-]").evaluateAll((els) => els.map((e) => e.getAttribute("data-testid")));
  expect(order.indexOf("story-arrival")).toBeLessThan(order.indexOf("story-sale"));
  expect(order.indexOf("story-sale")).toBeLessThan(order.indexOf("story-money"));

  await sales.getByTestId("activity-line").filter({ hasText: "Salim Traders bought 12 crates" }).first().click();
  await expect(page).toHaveURL(/\/(drafts|lots)\//);
});

test("Sales and Money list the day with totals, read-only", async ({ page }) => {
  const ws = await openSample(page);
  test.skip(!(await activityAvailable(page, ws)), "GET /api/workspaces/{id}/activity is not deployed on this stack");
  const lot = await createLot(page, ws, "Ramesh Kumar", "40");
  const salim = await findParty(page, ws, "Salim Traders");
  await saleViaApi(page, ws, lot.id, salim.id, "10", "300", "cash");
  const collection = await createDraft(page, ws, "/api/collections/drafts", { party_id: salim.id, amount_paise: "100000", mode: "cash" });
  await confirmViaApi(page, ws, collection);

  await page.goto(`/w/${ws}/sales`);
  await expect(page.getByRole("heading", { level: 1, name: "Sales" })).toBeVisible();
  const row = page.getByTestId("sale-row").filter({ visible: true }).filter({ hasText: "Salim Traders" }).first();
  await expect(row).toContainText("₹3,000.00");
  await expect(row).toContainText("Cash");
  await expect(row).toContainText(lot.short_ref);
  await expectNoEntryFields(page, "sales");

  await page.goto(`/w/${ws}/money`);
  await expect(page.getByRole("heading", { level: 1, name: "Money" })).toBeVisible();
  await expect(page.getByTestId("money-list")).toContainText("Salim Traders paid");
  // Collected = cash-sale receipt (₹3,000) + collection (₹1,000), per the activity contract.
  await expect(page.getByTestId("money-total-in")).toContainText("₹4,000.00");
  await page.getByRole("button", { name: /^Advances/ }).click();
  await expect(page.getByRole("button", { name: /^Advances/ })).toHaveAttribute("aria-pressed", "true");
  await expectNoEntryFields(page, "money");
});

test("Farmers & Buyers shows balances as lena hai / dena hai, never a minus sign", async ({ page }) => {
  const ws = await openSample(page);
  const lot = await createLot(page, ws, "Ramesh Kumar", "40");
  const salim = await findParty(page, ws, "Salim Traders");
  await saleViaApi(page, ws, lot.id, salim.id, "12", "340");

  await page.goto(`/w/${ws}/parties`);
  await expect(page.getByRole("heading", { level: 1, name: "Farmers & Buyers" })).toBeVisible();
  const card = page.getByTestId("party-card").filter({ hasText: "Salim Traders" });
  const balance = card.getByTestId("party-balance");
  await expect(balance).toHaveAttribute("data-direction", "lena");
  await expect(balance).toContainText("लेना है");
  await expect(page.locator("main")).not.toContainText("-₹");
  await expectNoEntryFields(page, "parties");
});

test("empty sections say what to speak and link to the assistant with a hint", async ({ page }) => {
  const ws = await openSample(page);
  await page.goto(`/w/${ws}/lots`);
  const speak = page.getByTestId("speak-arrival").first();
  await expect(speak).toHaveAttribute("href", new RegExp(`/w/${ws}/assistant\\?hint=arrival$`));
  await page.goto(`/w/${ws}/parties`);
  await expect(page.getByTestId("speak-party").first()).toHaveAttribute("href", /assistant\?hint=party$/);
});

test("the date picker opens a past day and keeps it in the URL", async ({ page }) => {
  const ws = await openSample(page);
  await page.goto(`/w/${ws}`);
  const before = await page.getByTestId("home-date").innerText();
  await page.getByRole("button", { name: "Previous day" }).click();
  await expect(page).toHaveURL(/\?date=\d{4}-\d{2}-\d{2}$/);
  await expect(page.getByTestId("home-date")).not.toHaveText(before);
  await expect(page.getByTestId("home-speak")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Next day" })).toBeEnabled();
  await page.getByRole("button", { name: "Today", exact: true }).click();
  await expect(page).not.toHaveURL(/date=/);
  await expect(page.getByRole("button", { name: "Next day" })).toBeDisabled();
});

test("read-only sections pass axe and fit the screen", async ({ page }) => {
  const ws = await openSample(page);
  const lot = await createLot(page, ws, "Ramesh Kumar", "40");
  const ramesh = await findParty(page, ws, "Ramesh Kumar");
  for (const path of ["", "parties", `parties/${ramesh.id}`, "lots", `lots/${lot.id}`, "sales", "money", "reports", "statements"]) {
    await page.goto(`/w/${ws}${path ? `/${path}` : ""}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.waitForLoadState("networkidle");
    await expectNoAxeViolations(page, path || "today");
    await expectNoHorizontalOverflow(page);
    if (path !== "reports" && path !== "statements") await expectNoEntryFields(page, path || "today");
  }
});

test("lot and party detail are read-only and point to Speak", async ({ page }) => {
  const ws = await openSample(page);
  const lot = await createLot(page, ws, "Ramesh Kumar", "40");
  const salim = await findParty(page, ws, "Salim Traders");
  await saleViaApi(page, ws, lot.id, salim.id, "12", "340");

  await page.goto(`/w/${ws}/lots/${lot.id}`);
  await expect(page.getByTestId("lot-detail-available")).toHaveText("28 crates");
  await expect(page.getByTestId("speak-button").first()).toHaveAttribute("href", /assistant\?hint=sale$/);
  await expect(page.getByRole("button", { name: /Carry forward|Return stock|Close lot/ })).toHaveCount(0);
  await expect(page.getByRole("link", { name: /Correct this/ })).toHaveCount(0);
  await expectNoEntryFields(page, "lot detail");

  await page.goto(`/w/${ws}/parties/${salim.id}`);
  await expect(page.getByTestId("party-net-balance")).toHaveAttribute("data-direction", "lena");
  await expect(page.getByTestId("party-balances")).toBeVisible();
  await expect(page.getByTestId("speak-button").first()).toBeVisible();
  await expect(page.getByRole("button", { name: /There was no earlier balance/ })).toHaveCount(0);
  await expect(page.getByRole("link", { name: /Correct this|Merge duplicate/ })).toHaveCount(0);
  await expectNoEntryFields(page, "party detail");
});

test("lot and party detail show everything recorded against them", async ({ page }) => {
  const ws = await openSample(page);
  const lot = await createLot(page, ws, "Ramesh Kumar", "40");
  const salim = await findParty(page, ws, "Salim Traders");
  const ramesh = await findParty(page, ws, "Ramesh Kumar");
  await saleViaApi(page, ws, lot.id, salim.id, "12", "340");
  const scoped = await api<{ lot_id?: string | null }>(page, ws, "GET", `/api/workspaces/${ws}/activity?lot_id=${lot.id}`);
  test.skip(scoped.status !== 200 || scoped.body.lot_id !== lot.id, "activity lot_id/party_id filters are not deployed on this stack");

  await page.goto(`/w/${ws}/lots/${lot.id}`);
  await expect(page.getByTestId("lot-sold")).toContainText("12 crates");
  const history = page.getByTestId("record-history");
  await expect(history.getByTestId("history-arrival")).toContainText("Ramesh Kumar brought 40 crates Tomato");
  await expect(history.getByTestId("history-sale")).toContainText("Salim Traders bought 12 crates Tomato");

  await page.goto(`/w/${ws}/parties/${salim.id}`);
  const salimHistory = page.getByTestId("record-history");
  await expect(salimHistory).toContainText("Salim Traders bought 12 crates Tomato");
  await expect(salimHistory.getByTestId("history-arrival")).toHaveCount(0);

  await page.goto(`/w/${ws}/parties/${ramesh.id}`);
  await expect(page.getByTestId("record-history").getByTestId("history-arrival")).toContainText("40 crates");
});
