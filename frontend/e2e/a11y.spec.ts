import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { openSample, startFarmerDraft, uniqueSuffix } from "./helpers";

async function expectNoViolations(page: Page, label: string) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  const summary = results.violations.map((v) => `${v.id} (${v.impact}): ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
  expect(summary, `${label} accessibility violations`).toEqual([]);
}

test("public screens have no axe violations", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expectNoViolations(page, "landing");

  await page.goto("/login");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expectNoViolations(page, "login");
});

test("workspace screens have no axe violations", async ({ page }) => {
  const ws = await openSample(page);
  await expectNoViolations(page, "home");

  for (const [path, label] of [
    ["parties", "parties"],
    ["parties/new", "new party"],
    ["lots", "lots"],
    ["lots/new", "new lot"],
    ["more", "more"],
    ["settings", "settings"],
    ["team", "team"],
  ] as const) {
    await page.goto(`/w/${ws}/${path}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.waitForLoadState("networkidle");
    await expectNoViolations(page, label);
  }

  await page.goto(`/w/${ws}/parties/new`);
  await page.getByRole("button", { name: "Preview" }).click();
  await expect(page.getByText("Please fix these before continuing")).toBeVisible();
  await expectNoViolations(page, "new party with errors");

  await startFarmerDraft(page, ws, { name: `Axe Farmer ${uniqueSuffix()}`, locality: "Testpur" });
  await expect(page.getByRole("button", { name: "Confirm and save" })).toBeVisible();
  await expectNoViolations(page, "party draft preview");
});

test("keyboard users can reach the sample entry and see focus", async ({ page }) => {
  await page.goto("/");
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to main content" })).toBeFocused();
  let reached = false;
  for (let i = 0; i < 15 && !reached; i += 1) {
    await page.keyboard.press("Tab");
    reached = await page.getByRole("button", { name: "Try the sample workspace" }).evaluate((el) => el === document.activeElement);
  }
  expect(reached).toBe(true);
  const outline = await page.getByRole("button", { name: "Try the sample workspace" }).evaluate((el) => getComputedStyle(el).outlineStyle);
  expect(outline).not.toBe("none");
});
