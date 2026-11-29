import { execSync } from "node:child_process";
import { expect, type APIRequestContext, type Page } from "@playwright/test";

export async function apiCall<T>(page: Page, method: string, path: string, workspaceId: string | null, body?: unknown): Promise<{ status: number; body: T }> {
  return page.evaluate(
    async ({ method, path, workspaceId, body }) => {
      if (method !== "GET" && !document.cookie.includes("ts_csrf=")) await fetch("/api/config", { credentials: "include" });
      const csrf = /(?:^|;\s*)ts_csrf=([^;]+)/.exec(document.cookie)?.[1];
      const headers: Record<string, string> = { Accept: "application/json" };
      if (body !== undefined) headers["Content-Type"] = "application/json";
      if (workspaceId) headers["X-Workspace-Id"] = workspaceId;
      if (csrf && method !== "GET") headers["X-CSRF-Token"] = decodeURIComponent(csrf);
      const res = await fetch(path, { method, headers, credentials: "include", body: body === undefined ? undefined : JSON.stringify(body) });
      const text = await res.text();
      return { status: res.status, body: (text ? JSON.parse(text) : null) as T };
    },
    { method, path, workspaceId, body },
  );
}

interface DraftLike {
  id: string;
  revision: number;
  preview_hash: string;
  can_confirm: boolean;
  receipt?: { result?: { lot?: { id: string; short_ref: string }; party?: { id: string } } } | null;
}

export async function createAndConfirm(page: Page, workspaceId: string, path: string, body: unknown): Promise<DraftLike> {
  const created = await apiCall<DraftLike>(page, "POST", path, workspaceId, body);
  expect(created.status, `${path} -> ${JSON.stringify(created.body)}`).toBeLessThan(300);
  const d = created.body;
  const confirmed = await apiCall<{ receipt: DraftLike["receipt"] }>(page, "POST", `/api/drafts/${d.id}/confirm`, workspaceId, {
    revision: d.revision,
    preview_hash: d.preview_hash,
    idempotency_key: `e2e-${d.id}-${d.revision}`,
  });
  expect(confirmed.status, `confirm ${path} -> ${JSON.stringify(confirmed.body)}`).toBe(200);
  return { ...d, receipt: confirmed.body.receipt };
}

export async function createOpenLot(page: Page, workspaceId: string, suffix: string): Promise<{ lotId: string; lotRef: string }> {
  const party = await createAndConfirm(page, workspaceId, "/api/parties/drafts", {
    display_name: `Close Farmer ${suffix}`,
    roles: ["farmer"],
    locality: `Village ${suffix}`,
  });
  const farmerId = party.receipt?.result?.party?.id;
  expect(farmerId).toBeTruthy();
  const lot = await createAndConfirm(page, workspaceId, "/api/lots/drafts", {
    farmer_id: farmerId,
    crop: "Onion",
    quantity: "10",
    unit: "bag",
    advance_context: { kind: "none" },
    transport_paise: "0",
    labour_flat_paise: "0",
  });
  const l = lot.receipt?.result?.lot;
  expect(l?.id).toBeTruthy();
  return { lotId: l!.id, lotRef: l!.short_ref };
}

const otpCommand = process.env.E2E_OTP_FROM_LOG_CMD;
export const canLoginWithOtp = Boolean(otpCommand);

export async function loginWithOtp(request: APIRequestContext, phoneE164: string): Promise<void> {
  const config = await request.get("/api/config");
  const csrf = config.headersArray().find((h) => h.name.toLowerCase() === "set-cookie" && h.value.startsWith("ts_csrf="))?.value.split(";")[0]?.split("=")[1];
  const headers: Record<string, string> = csrf ? { "X-CSRF-Token": decodeURIComponent(csrf) } : {};
  const ch = await request.post("/api/auth/otp/request", { data: { phone: phoneE164 }, headers });
  expect(ch.status()).toBeLessThan(300);
  const { challenge_id } = (await ch.json()) as { challenge_id: string };
  let code = "";
  for (let i = 0; i < 10 && !code; i += 1) {
    const out = execSync(otpCommand!, { encoding: "utf8", env: { ...process.env, E2E_PHONE: phoneE164 } });
    code = [...out.matchAll(/\b(\d{6})\b/g)].at(-1)?.[1] ?? "";
    if (!code) await new Promise((r) => setTimeout(r, 500));
  }
  expect(code).toMatch(/^\d{6}$/);
  const v = await request.post("/api/auth/otp/verify", { data: { challenge_id, code }, headers });
  expect(v.status()).toBeLessThan(300);
}
