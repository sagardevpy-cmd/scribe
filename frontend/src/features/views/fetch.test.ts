import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchActivity, fetchScopedActivity } from "./activity";

function respond(...bodies: { status?: number; body: unknown }[]) {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) => {
      calls.push(url);
      const next = bodies.shift() ?? { body: {} };
      return Promise.resolve(new Response(JSON.stringify(next.body), { status: next.status ?? 200, headers: { "Content-Type": "application/json" } }));
    }),
  );
  return calls;
}

const sale = (id: string, at: string) => ({ kind: "sale", subtype: "full_settlement", id, event_id: id, occurred_at: at, parties: [], amount_paise: "100", quantity: "1", unit: "crate" });

afterEach(() => vi.unstubAllGlobals());

describe("fetchActivity", () => {
  it("follows next_cursor and returns the whole day oldest first", async () => {
    const calls = respond(
      { body: { date: "2026-11-29", items: [sale("b", "2026-11-29T09:00:00Z")], next_cursor: "c1", totals: { sales_count: 2, sales_value_paise: "200", fee_only_value_paise: "0" } } },
      { body: { items: [sale("a", "2026-11-29T08:00:00Z")], next_cursor: null } },
    );
    const day = await fetchActivity("ws1", "2026-11-29");
    expect(calls[0]).toBe("/api/workspaces/ws1/activity?date=2026-11-29&limit=200");
    expect(calls[1]).toContain("cursor=c1");
    expect(day.items.map((i) => i.id)).toEqual(["sale:a", "sale:b"]);
    expect(day.totals.sales_gross_paise).toBe("200");
    expect(day.complete).toBe(true);
  });

  it("falls back to arrivals only when the role may not read the feed", async () => {
    respond({ status: 403, body: { error: { code: "forbidden", message: "No." } } }, { body: { items: [] } });
    const day = await fetchActivity("ws1", "2026-11-29");
    expect(day.complete).toBe(false);
    expect(day.restricted).toBe(true);
  });
});

describe("fetchScopedActivity", () => {
  it("returns the lot history when the server echoes the filter", async () => {
    respond({ body: { lot_id: "l1", items: [sale("a", "2026-11-29T08:00:00Z")], next_cursor: null, totals: null } });
    expect((await fetchScopedActivity("ws1", { lot_id: "l1" }))?.length).toBe(1);
  });

  it("refuses a feed that ignored the filter instead of showing the whole day as the lot's history", async () => {
    respond({ body: { date: "2026-11-29", items: [sale("a", "2026-11-29T08:00:00Z")], next_cursor: null } });
    expect(await fetchScopedActivity("ws1", { lot_id: "l1" })).toBeNull();
  });
});
