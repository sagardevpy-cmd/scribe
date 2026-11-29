import { describe, expect, it } from "vitest";
import type { Lot } from "../../api/types";
import { arrivalsFromLots, deriveTotals, moneyOutPaise, normaliseActivity } from "./activity";
import { describeItem, itemAmount } from "./describe";

const ramesh = { id: "p1", short_ref: "F-1", name: "Ramesh", role: "farmer" };
const salim = { id: "p2", short_ref: "B-1", name: "Salim Traders", role: "buyer" };
const lot = { id: "l1", short_ref: "L-12", crop: "Tomato", quantity: "40", unit: "crate" };

// Shape from docs/plan/slice-1-contract.md "Day activity feed" (newest first on the wire).
const wire = {
  date: "2026-11-29",
  day_status: "open",
  items: [
    { kind: "lot", subtype: "lot_return", id: "r1", event_id: "e5", occurred_at: "2026-11-29T09:00:00Z", parties: [ramesh], lot, quantity: "5", unit: "crate", detail: { reason: "unsold" } },
    { kind: "money", subtype: "payout", id: "p1", event_id: "e4", occurred_at: "2026-11-29T08:00:00Z", parties: [ramesh], amount_paise: "150000", payment_mode: "upi", direction: "out" },
    { kind: "money", subtype: "collection", id: "c1", event_id: "e3", occurred_at: "2026-11-29T07:00:00Z", parties: [salim], amount_paise: "200000", payment_mode: "cash", direction: "in" },
    { kind: "sale", subtype: "full_settlement", id: "s1", event_id: "e2", short_ref: "R-2", occurred_at: "2026-11-29T05:00:00Z", parties: [ramesh, salim], lot, quantity: "12", unit: "crate", rate: "340.00", amount_paise: "408000", payment_mode: "credit", draft_id: "d2" },
    { kind: "arrival", subtype: "lot_intake", id: "a1", event_id: "e1", short_ref: "R-1", occurred_at: "2026-11-29T03:00:00Z", parties: [ramesh], lot, quantity: "40", unit: "crate", draft_id: "d1" },
  ],
  next_cursor: null,
};

describe("normaliseActivity", () => {
  const day = normaliseActivity(wire, "2026-11-29");

  it("orders the day from the first arrival onwards", () => {
    expect(day.items.map((i) => i.kind)).toEqual(["lot_intake", "sale", "collection", "payout", "return"]);
    expect(day.items.map((i) => i.group)).toEqual(["arrival", "sale", "money", "money", "lot"]);
  });

  it("derives totals when the server sends none", () => {
    expect(day.totals.arrivals_count).toBe(1);
    expect(day.totals.quantity_in).toEqual([{ unit: "crate", quantity: "40" }]);
    expect(day.totals.sales_gross_paise).toBe("408000");
    expect(day.totals.quantity_sold).toEqual([{ unit: "crate", quantity: "12" }]);
    expect(day.totals.collections_paise).toBe("200000");
    expect(moneyOutPaise(day.totals)).toBe("150000");
  });

  it("prefers server totals and keeps fee-only value out of sales", () => {
    const d = normaliseActivity(
      {
        ...wire,
        totals: { arrivals_count: 2, arrival_quantity_by_unit: { crate: "50" }, sales_count: 7, sales_value_paise: "1000", fee_only_value_paise: "300", collected_paise: "5", advances_paise: "100", intake_advances_paise: "50" },
      },
      "2026-11-29",
    );
    expect(d.totals.sales_count).toBe(7);
    expect(d.totals.sales_gross_paise).toBe("700");
    expect(d.totals.fee_only_value_paise).toBe("300");
    expect(d.totals.quantity_in).toEqual([{ unit: "crate", quantity: "50" }]);
    expect(d.totals.advances_paise).toBe("150");
    expect(d.totals.quantity_sold).toEqual([{ unit: "crate", quantity: "12" }]);
  });

  it("drops malformed items instead of failing the page", () => {
    expect(normaliseActivity({ items: [null, 3, { at: "x" }, { kind: "bogus", id: "1" }] }, "2026-11-29").items).toEqual([]);
    expect(normaliseActivity(null, "2026-11-29").date).toBe("2026-11-29");
  });

  it("leaves reversed records out of totals", () => {
    const items = normaliseActivity({ items: [{ ...wire.items[0], reversed: true }] }, "2026-11-29").items;
    expect(deriveTotals(items).sales_count).toBe(0);
  });
});

describe("describeItem", () => {
  const day = normaliseActivity(wire, "2026-11-29");
  const [arrival, sale, collection, payout, ret] = day.items;

  it("tells the arrival as who brought what", () => {
    expect(describeItem(arrival!).title).toBe("Ramesh brought 40 crates Tomato");
    expect(describeItem(arrival!).detail).toContain("Lot L-12");
  });

  it("tells the sale with buyer, quantity, rate and mode", () => {
    const t = describeItem(sale!);
    expect(t.title).toBe("Salim Traders bought 12 crates Tomato");
    expect(t.detail).toBe("₹340 per crate · from Ramesh · Lot L-12 · Udhaar (credit)");
  });

  it("never shows a minus sign on amounts", () => {
    expect(itemAmount(payout!)).toEqual({ text: "₹1,500.00", tone: "out", label: "out" });
    expect(itemAmount(collection!)).toEqual({ text: "₹2,000.00", tone: "in", label: "in" });
    const signed = normaliseActivity(
      { items: [{ kind: "money", subtype: "payout", id: "neg", event_id: "e", occurred_at: "2026-11-29T10:00:00Z", parties: [ramesh], amount_paise: "-150000", direction: "out" }] },
      "2026-11-29",
    );
    expect(itemAmount(signed.items[0]!)).toEqual({ text: "₹1,500.00", tone: "out", label: "out" });
    for (const item of [...day.items, ...signed.items]) expect(itemAmount(item)?.text ?? "").not.toContain("-");
  });

  it("shows a settlement net as who owes whom, including a negative net", () => {
    const settle = (net: string) =>
      normaliseActivity({ items: [{ kind: "money", subtype: "settlement", id: net, event_id: "e", occurred_at: "2026-11-29T10:00:00Z", parties: [ramesh], amount_paise: net, detail: { net_paise: net } }] }, "2026-11-29");
    const owed = settle("1222700");
    expect(itemAmount(owed.items[0]!)).toEqual({ text: "₹12,227.00", tone: "out", label: "देना है · to pay" });
    const short = settle("-50000");
    expect(itemAmount(short.items[0]!)).toEqual({ text: "₹500.00", tone: "in", label: "लेना है · to receive" });
    expect(short.totals.settlements_net_paise).toBe("-50000");
    expect(short.totals.settlements_count).toBe(1);
  });

  it("maps wire subtypes to record kinds", () => {
    expect(ret!.kind).toBe("return");
    expect(describeItem(ret!).title).toBe("Returned 5 crates to Ramesh");
  });
});

describe("arrivalsFromLots", () => {
  it("keeps only arrivals on the business date in Kolkata", () => {
    const l = {
      id: "l1",
      short_ref: "L-12",
      farmer: { id: "p1", short_ref: "F-1", display_name: "Ramesh" },
      crop: "Tomato",
      unit: "crate",
      status: "open",
      received_quantity: "50",
      available_quantity: "50",
      charge_snapshot: {},
      created_at: "2026-11-28T20:00:00Z",
      arrivals: [
        { id: "a1", quantity: "40", confirmed_at: "2026-11-28T20:00:00Z", receipt_ref: "R-1" },
        { id: "a2", quantity: "10", confirmed_at: "2026-11-29T19:00:00Z", receipt_ref: "R-2" },
      ],
    } satisfies Lot;
    const items = arrivalsFromLots([l], "2026-11-29");
    expect(items.map((i) => [i.id, i.kind])).toEqual([["arrival:a1", "lot_intake"]]);
  });
});
