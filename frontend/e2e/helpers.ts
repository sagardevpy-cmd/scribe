import { expect, type Page } from "@playwright/test";

export function uniqueSuffix(): string {
  return `${Date.now().toString(36)}${Math.floor(Math.random() * 1e4).toString(36)}`;
}

export async function openSample(page: Page): Promise<string> {
  await page.goto("/");
  await page.getByRole("button", { name: "Try the sample workspace" }).click();
  await page.waitForURL(/\/w\/[^/]+$/);
  await expect(page.getByTestId("sample-banner")).toContainText("Sample workspace — fictional data");
  const match = /\/w\/([^/]+)/.exec(new URL(page.url()).pathname);
  if (!match?.[1]) throw new Error(`No workspace id in ${page.url()}`);
  return match[1];
}

export async function expectNoHorizontalOverflow(page: Page): Promise<void> {
  const overflow = await page.evaluate(() => {
    const doc = document.documentElement;
    return { scrollWidth: doc.scrollWidth, clientWidth: doc.clientWidth, bodyScroll: document.body.scrollWidth };
  });
  expect(overflow.scrollWidth, `document scrollWidth ${overflow.scrollWidth} > clientWidth ${overflow.clientWidth}`).toBeLessThanOrEqual(overflow.clientWidth);
  expect(overflow.bodyScroll).toBeLessThanOrEqual(overflow.clientWidth);
}

export interface FarmerInput {
  name: string;
  locality?: string;
  script?: string;
  phone?: string;
}

export async function startFarmerDraft(page: Page, workspaceId: string, farmer: FarmerInput): Promise<void> {
  await page.goto(`/w/${workspaceId}/parties/new?role=farmer`);
  await page.getByLabel("Name", { exact: true }).fill(farmer.name);
  if (farmer.script) await page.getByLabel(/Name in their own script/).fill(farmer.script);
  await expect(page.getByRole("checkbox", { name: /Farmer/ })).toBeChecked();
  if (farmer.locality) await page.getByLabel(/Village or locality/).fill(farmer.locality);
  if (farmer.phone) await page.getByLabel(/^Phone/).fill(farmer.phone);
  await page.getByRole("button", { name: "Preview" }).click();
  await page.waitForURL(/\/drafts\//);
}

export async function confirmDraft(page: Page): Promise<void> {
  const confirm = page.getByRole("button", { name: "Confirm and save" });
  await expect(confirm).toBeEnabled();
  await confirm.click();
  await expect(page.getByRole("heading", { name: "Saved" })).toBeVisible();
}

export async function fillIfVisible(page: Page, label: RegExp, value: string): Promise<void> {
  const field = page.getByLabel(label);
  if ((await field.count()) > 0 && (await field.first().isVisible())) await field.first().fill(value);
}
