import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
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

test("WhatsApp linking shows an honest unconfigured state when the server has no WhatsApp", async ({ page, request }) => {
  const config = (await (await request.get("/api/config")).json()) as { providers: { whatsapp: { configured: boolean } } };
  const ws = await openSample(page);
  await page.goto(`/w/${ws}/whatsapp`);
  await expect(page.getByRole("heading", { name: "Connect WhatsApp", level: 1 })).toBeVisible();
  if (!config.providers.whatsapp.configured) {
    await expect(page.getByText("Not available in the sample").or(page.getByTestId("whatsapp-unconfigured"))).toBeVisible();
  }
  await expect(page.getByTestId("link-code")).toHaveCount(0);
});

test("slice 4 screens have no axe violations and no horizontal overflow", async ({ page }) => {
  const ws = await openSample(page);
  for (const [path, label] of [
    ["day-close", "day close"],
    ["inbox", "inbox"],
    ["whatsapp", "whatsapp"],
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
