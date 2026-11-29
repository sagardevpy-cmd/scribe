import { expect, test } from "@playwright/test";
import { openSample } from "./helpers";
import { createLot, findParty } from "./s2-helpers";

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
