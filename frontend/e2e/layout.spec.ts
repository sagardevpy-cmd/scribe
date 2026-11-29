import { expect, test } from "@playwright/test";
import { expectNoHorizontalOverflow, openSample } from "./helpers";

test.use({ viewport: { width: 360, height: 740 } });

test("no horizontal scrolling at 360px on main screens", async ({ page }) => {
  await page.goto("/");
  await expectNoHorizontalOverflow(page);
  await page.goto("/login");
  await expectNoHorizontalOverflow(page);

  const ws = await openSample(page);
  await expectNoHorizontalOverflow(page);
  for (const path of ["parties", "parties/new", "lots", "lots/new", "more", "settings", "team"]) {
    await page.goto(`/w/${ws}/${path}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.waitForLoadState("networkidle");
    await expectNoHorizontalOverflow(page);
  }
});

test("bottom navigation is visible and targets are at least 44px on mobile", async ({ page }) => {
  await openSample(page);
  const nav = page.getByRole("navigation", { name: "Main" });
  await expect(nav).toBeVisible();
  for (const label of ["Home", "Lots", "Parties", "More"]) {
    const box = await nav.getByRole("link", { name: label }).boundingBox();
    expect(box?.height ?? 0).toBeGreaterThanOrEqual(44);
    expect(box?.width ?? 0).toBeGreaterThanOrEqual(44);
  }
});
