import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { whatsappEnabled } from "./auth-helpers";
import { expectNoHorizontalOverflow, openSample } from "./helpers";

async function expectNoViolations(page: Page, label: string) {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  const summary = results.violations.map((v) => `${v.id} (${v.impact}): ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
  expect(summary, `${label} accessibility violations`).toEqual([]);
}

test("notifications inbox renders with a nav entry", async ({ page }) => {
  const ws = await openSample(page);
  await expect(page.getByTestId("inbox-link")).toBeVisible();
  await page.getByTestId("inbox-link").click();
  await page.waitForURL(new RegExp(`/w/${ws}/inbox$`));
  await expect(page.getByRole("heading", { name: "Alerts", level: 1 })).toBeVisible();
  await expect(page.getByTestId("inbox-empty").or(page.getByTestId("inbox-list"))).toBeVisible();
});

test("WhatsApp is hidden when the server has it switched off: no menu entry, /whatsapp goes to Settings", async ({ page, request }) => {
  test.skip(await whatsappEnabled(request), "WhatsApp is enabled on this server");
  const ws = await openSample(page);
  await page.goto(`/w/${ws}/more`);
  await expect(page.getByRole("heading", { name: "More", level: 1 })).toBeVisible();
  await expect(page.getByText("Connect WhatsApp")).toHaveCount(0);
  await page.goto(`/w/${ws}/whatsapp`);
  await page.waitForURL(new RegExp(`/w/${ws}/settings$`));
  await expect(page.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();
  await expect(page.getByTestId("link-code")).toHaveCount(0);
  await page.goto(`/w/${ws}/preferences`);
  await expect(page.getByRole("heading", { name: "My preferences", level: 1 })).toBeVisible();
  await expect(page.getByText(/WhatsApp/)).toHaveCount(0);
});

test("slice 4 screens have no axe violations and no horizontal overflow", async ({ page }) => {
  const ws = await openSample(page);
  for (const [path, label] of [
    ["day-close", "day close"],
    ["inbox", "inbox"],
    ["preferences", "preferences"],
    ["offline", "offline queue"],
    ["team", "team"],
    ["more", "more"],
  ] as const) {
    await page.goto(`/w/${ws}/${path}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expectNoViolations(page, label);
    await expectNoHorizontalOverflow(page);
  }
});
