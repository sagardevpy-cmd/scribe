import { expect, type Page } from "@playwright/test";

export function uniqueSuffix(): string {
  return `${Date.now().toString(36)}${Math.floor(Math.random() * 1e4).toString(36)}`;
}

export async function openSample(page: Page): Promise<string> {
  await page.goto("/");
  await page.getByTestId("explore-sample").click();
  await page.waitForURL(/\/w\/[^/]+$/);
  await expect(page.getByTestId("sample-banner")).toContainText("Sample business — fictional data");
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

/**
 * D40: there is no party form in the UI any more. Tests create the same draft the voice pipeline would,
 * through the shared draft API, then review/confirm it on the draft page like a user would.
 */
export async function startFarmerDraft(page: Page, workspaceId: string, farmer: FarmerInput): Promise<void> {
  const draftId = await page.evaluate(
    async ({ ws, farmer }) => {
      const read = () => document.cookie.split("; ").find((c) => c.startsWith("ts_csrf="))?.split("=")[1];
      if (!read()) await fetch("/api/config", { credentials: "include" });
      const body: Record<string, unknown> = { display_name: farmer.name, roles: ["farmer"] };
      if (farmer.script) body["original_script_name"] = farmer.script;
      if (farmer.locality) body["locality"] = farmer.locality;
      if (farmer.phone) body["phone"] = farmer.phone;
      const res = await fetch("/api/parties/drafts", {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json", "X-Workspace-Id": ws, "X-CSRF-Token": decodeURIComponent(read() ?? "") },
        body: JSON.stringify(body),
      });
      if (!res.ok) throw new Error(`party draft failed: ${res.status} ${await res.text()}`);
      return ((await res.json()) as { id: string }).id;
    },
    { ws: workspaceId, farmer },
  );
  await page.goto(`/w/${workspaceId}/drafts/${draftId}`);
  await expect(page.getByTestId("draft-status")).toBeVisible();
}

/**
 * D41: complete voice entries are recorded by the server (same confirm controller), not by a tap.
 * Tests reproduce that server step through the confirm API, then check the saved receipt in the UI.
 */
export async function confirmDraft(page: Page): Promise<void> {
  const m = /\/w\/([^/]+)\/drafts\/([^/?#]+)/.exec(new URL(page.url()).pathname);
  if (!m) throw new Error(`Not on a draft page: ${page.url()}`);
  const [, ws, draftId] = m;
  const status = await page.evaluate(
    async ({ ws, draftId }) => {
      const read = () => document.cookie.split("; ").find((c) => c.startsWith("ts_csrf="))?.split("=")[1];
      if (!read()) await fetch("/api/config", { credentials: "include" });
      const headers = { "Content-Type": "application/json", "X-Workspace-Id": ws!, "X-CSRF-Token": decodeURIComponent(read() ?? "") };
      const d = (await (await fetch(`/api/drafts/${draftId}`, { credentials: "include", headers })).json()) as { revision: number; preview_hash: string };
      const res = await fetch(`/api/drafts/${draftId}/confirm`, {
        method: "POST",
        credentials: "include",
        headers,
        body: JSON.stringify({ revision: d.revision, preview_hash: d.preview_hash, idempotency_key: crypto.randomUUID() }),
      });
      return res.status;
    },
    { ws, draftId },
  );
  expect(status, "server-side record (confirm API)").toBe(200);
  await page.reload();
  await expect(page.getByRole("heading", { name: "Saved" })).toBeVisible();
}

export async function fillIfVisible(page: Page, label: RegExp, value: string): Promise<void> {
  const field = page.getByLabel(label);
  if ((await field.count()) > 0 && (await field.first().isVisible())) await field.first().fill(value);
}
