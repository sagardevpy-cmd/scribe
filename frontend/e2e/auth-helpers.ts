import { expect, type APIRequestContext, type Page } from "@playwright/test";
import { uniqueSuffix } from "./helpers";

export const E2E_PASSWORD = "correct horse battery";

export function uniqueEmail(tag = "e2e"): string {
  return `${tag}+${Date.now()}${uniqueSuffix()}@example.test`;
}

async function csrfHeaders(request: APIRequestContext): Promise<Record<string, string>> {
  const config = await request.get("/api/config");
  const fromHeader = config
    .headersArray()
    .find((h) => h.name.toLowerCase() === "set-cookie" && h.value.startsWith("ts_csrf="))
    ?.value.split(";")[0]
    ?.split("=")[1];
  const fromStore = (await request.storageState()).cookies.find((c) => c.name === "ts_csrf")?.value;
  const token = fromHeader ?? fromStore;
  return token ? { "X-CSRF-Token": decodeURIComponent(token) } : {};
}

/** Creates a real account through the API; the request context keeps the session cookies. */
export async function signupViaApi(request: APIRequestContext, email: string, password = E2E_PASSWORD, displayName?: string): Promise<void> {
  const res = await request.post("/api/auth/signup", {
    data: { email, password, ...(displayName ? { display_name: displayName } : {}) },
    headers: await csrfHeaders(request),
  });
  expect(res.status(), await res.text()).toBe(201);
}

export async function createWorkspaceViaApi(request: APIRequestContext, businessName: string): Promise<string> {
  const res = await request.post("/api/workspaces", {
    headers: await csrfHeaders(request),
    data: {
      business_name: businessName,
      mandi_city: "Nashik",
      shop_ref: null,
      configuration: "commission_agent",
      preferred_language: "en",
      day_close_reminder_time: "20:00",
      charges: { commission: { payer: "farmer", farmer_percent: "6", buyer_percent: "0" }, labour: { basis: "none" }, transport: { basis: "none" } },
    },
  });
  expect(res.status(), await res.text()).toBeLessThan(300);
  return ((await res.json()) as { id: string }).id;
}

export async function inviteViaApi(request: APIRequestContext, workspaceId: string, email: string, rolePreset = "sales"): Promise<string> {
  const res = await request.post("/api/invites", {
    headers: { ...(await csrfHeaders(request)), "X-Workspace-Id": workspaceId },
    data: { email, role_preset: rolePreset },
  });
  expect(res.status(), await res.text()).toBeLessThan(300);
  return ((await res.json()) as { token: string }).token;
}

export async function acceptInviteViaApi(request: APIRequestContext, token: string): Promise<number> {
  const res = await request.post(`/api/invites/${token}/accept`, { headers: await csrfHeaders(request) });
  return res.status();
}

export async function fillSignup(page: Page, email: string, password: string, name?: string): Promise<void> {
  if (name) await page.getByLabel("Your name (optional)").fill(name);
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Create a password").fill(password);
  await page.getByLabel("Confirm password").fill(password);
  await page.getByRole("button", { name: "Create account" }).click();
}

export async function fillLogin(page: Page, email: string, password: string): Promise<void> {
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Log in", exact: true }).click();
}

export async function whatsappEnabled(request: APIRequestContext): Promise<boolean> {
  const config = (await (await request.get("/api/config")).json()) as { whatsapp?: { enabled?: boolean }; providers?: { whatsapp?: { enabled?: boolean } } };
  return (config.whatsapp?.enabled ?? config.providers?.whatsapp?.enabled) === true;
}
