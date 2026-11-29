import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

export interface ApiResult<T = unknown> {
  status: number;
  body: T;
}

export async function api<T = unknown>(page: Page, workspaceId: string, method: string, path: string, body?: unknown): Promise<ApiResult<T>> {
  return page.evaluate(
    async ({ workspaceId, method, path, body }) => {
      const read = () => document.cookie.split("; ").find((c) => c.startsWith("ts_csrf="))?.split("=")[1];
      if (!read()) await fetch("/api/config", { credentials: "include" });
      const headers: Record<string, string> = { Accept: "application/json", "X-Workspace-Id": workspaceId };
      if (body !== undefined) headers["Content-Type"] = "application/json";
      const csrf = read();
      if (csrf && method !== "GET") headers["X-CSRF-Token"] = decodeURIComponent(csrf);
      const res = await fetch(path, { method, headers, credentials: "include", body: body === undefined ? undefined : JSON.stringify(body) });
      const text = await res.text();
      let parsed: unknown;
      try {
        parsed = text ? JSON.parse(text) : null;
      } catch {
        parsed = text;
      }
      return { status: res.status, body: parsed };
    },
    { workspaceId, method, path, body },
  ) as Promise<ApiResult<T>>;
}

interface DraftWire {
  id: string;
  revision: number;
  preview_hash: string;
  status: string;
  preview: Record<string, unknown>;
}

interface PartyWire {
  id: string;
  display_name: string;
  short_ref: string;
}

export async function routeAvailable(page: Page, workspaceId: string, method: string, path: string, body: unknown = {}): Promise<boolean> {
  const r = await api(page, workspaceId, method, path, method === "GET" ? undefined : body);
  return r.status !== 404 && r.status !== 405;
}

export async function findParty(page: Page, workspaceId: string, name: string): Promise<PartyWire> {
  const r = await api<{ items: PartyWire[] }>(page, workspaceId, "GET", `/api/parties?q=${encodeURIComponent(name)}`);
  const party = r.body.items.find((p) => p.display_name === name);
  if (!party) throw new Error(`Sample party ${name} not found`);
  return party;
}

export async function confirmViaApi(page: Page, workspaceId: string, draft: DraftWire): Promise<Record<string, unknown>> {
  const r = await api<Record<string, unknown>>(page, workspaceId, "POST", `/api/drafts/${draft.id}/confirm`, {
    revision: draft.revision,
    preview_hash: draft.preview_hash,
    idempotency_key: crypto.randomUUID(),
  });
  expect(r.status, JSON.stringify(r.body)).toBe(200);
  return r.body;
}

export async function createDraft(page: Page, workspaceId: string, path: string, body: unknown): Promise<DraftWire> {
  const r = await api<DraftWire>(page, workspaceId, "POST", path, body);
  expect([200, 201], `${path}: ${JSON.stringify(r.body)}`).toContain(r.status);
  return r.body;
}

export async function createLot(page: Page, workspaceId: string, farmerName = "Ramesh Kumar", quantity = "40"): Promise<{ id: string; short_ref: string }> {
  const farmer = await findParty(page, workspaceId, farmerName);
  const draft = await createDraft(page, workspaceId, "/api/lots/drafts", {
    farmer_id: farmer.id,
    crop: "Tomato",
    quantity,
    unit: "crate",
    advance_context: { kind: "none" },
    transport_paise: "0",
  });
  const res = await confirmViaApi(page, workspaceId, draft);
  const receipt = (res["receipt"] ?? {}) as { result?: { lot?: { id: string; short_ref: string } } };
  const lot = receipt.result?.lot;
  if (!lot) throw new Error(`Lot receipt missing: ${JSON.stringify(res)}`);
  return lot;
}

export async function saleViaApi(
  page: Page,
  workspaceId: string,
  lotId: string,
  buyerId: string,
  quantity: string,
  rate: string,
  mode: "credit" | "cash" = "credit",
): Promise<void> {
  const draft = await createDraft(page, workspaceId, "/api/sales/drafts", {
    lot_id: lotId,
    buyer_id: buyerId,
    quantity,
    rate_rupees: rate,
    price_unit: "crate",
    payment_mode: mode,
  });
  await confirmViaApi(page, workspaceId, draft);
}

export async function expectNoAxeViolations(page: Page, label: string): Promise<void> {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
  const summary = results.violations.map((v) => `${v.id} (${v.impact}): ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`);
  expect(summary, `${label} accessibility violations`).toEqual([]);
}
