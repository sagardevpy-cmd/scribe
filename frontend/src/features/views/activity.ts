import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { apiRequest, isApiError } from "../../api/client";
import { api } from "../../api/endpoints";
import type { DecimalString, Lot, Paise, Timestamp, UUID } from "../../api/types";
import { sumDecimals } from "../../components/app/dashboard";
import { todayInKolkata } from "../../lib/format";

// Client for GET /api/workspaces/{id}/activity (docs/plan/slice-1-contract.md, "Day activity feed").
// The wire `kind` is the group and `subtype` the record type; here `group` and `kind` respectively.

export type ActivityGroup = "arrival" | "sale" | "money" | "lot" | "correction" | "day";

export type ActivityKind =
  | "lot_intake"
  | "arrival"
  | "sale"
  | "collection"
  | "payout"
  | "advance"
  | "cost_payment"
  | "settlement"
  | "return"
  | "carry"
  | "lot_close"
  | "correction"
  | "party_merge"
  | "day_close"
  | (string & {});

export interface ActivityParty {
  id: UUID;
  short_ref: string;
  display_name: string;
  role?: string | null;
}

export interface ActivityLot {
  id: UUID;
  short_ref: string;
  crop: string;
  unit: string;
}

export interface ActivityItem {
  id: string;
  kind: ActivityKind;
  group: ActivityGroup;
  at: Timestamp;
  business_date: string | null;
  receipt_ref: string | null;
  draft_id: UUID | null;
  business_event_id: UUID | null;
  /** The farmer for sales/arrivals/payouts, the buyer for collections. */
  party: ActivityParty | null;
  /** The buyer on a sale. */
  counterparty: ActivityParty | null;
  lot: ActivityLot | null;
  quantity: DecimalString | null;
  unit: string | null;
  rate_rupees: DecimalString | null;
  price_unit: string | null;
  amount_paise: Paise | null;
  direction: "in" | "out" | null;
  mode: string | null;
  source: string | null;
  source_channel: string | null;
  summary: string | null;
  fee_only: boolean;
  reversed: boolean;
  detail: Record<string, unknown>;
}

export interface QuantityByUnit {
  unit: string;
  quantity: DecimalString;
}

export interface ActivityTotals {
  arrivals_count: number;
  quantity_in: QuantityByUnit[];
  sales_count: number;
  /** Full-settlement sales value; fee-only produce value is not broker money and is kept apart. */
  sales_gross_paise: Paise;
  fee_only_count: number;
  fee_only_value_paise: Paise;
  quantity_sold: QuantityByUnit[];
  collections_paise: Paise;
  payouts_paise: Paise;
  advances_paise: Paise;
  costs_paise: Paise;
  commission_paise: Paise;
  settlements_count: number;
  /** Signed sum of settlement nets: positive means farmers are owed (देना है), negative means they owe us. */
  settlements_net_paise: Paise;
}

export interface DayActivity {
  date: string;
  day_status: string | null;
  items: ActivityItem[];
  totals: ActivityTotals;
  /** False when the feed is unavailable (older server, or the role cannot see reports): only arrivals are known. */
  complete: boolean;
  /** True when the feed exists but this role is not allowed to read it. */
  restricted: boolean;
}

export type ActivityFilter = ActivityGroup | "";

const GROUPS: readonly ActivityGroup[] = ["arrival", "sale", "money", "lot", "correction", "day"];

const SUBTYPE_KIND: Record<string, ActivityKind> = {
  lot_intake: "lot_intake",
  lot_arrival: "arrival",
  full_settlement: "sale",
  fee_only: "sale",
  collection: "collection",
  payout: "payout",
  advance: "advance",
  cost_payment: "cost_payment",
  settlement: "settlement",
  lot_return: "return",
  lot_carry: "carry",
  lot_close: "lot_close",
  amendment: "correction",
  party_merge: "party_merge",
  day_close: "day_close",
};

type Raw = Record<string, unknown>;

function isObj(v: unknown): v is Raw {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function s(v: unknown): string | null {
  if (typeof v === "string") return v.length ? v : null;
  if (typeof v === "number" && Number.isFinite(v)) return String(v);
  return null;
}

function paiseOrNull(v: unknown): Paise | null {
  const out = s(v);
  return out && /^-?\d+$/.test(out) ? out : null;
}

function paise(v: unknown): Paise {
  return paiseOrNull(v) ?? "0";
}

function count(v: unknown): number {
  const n = typeof v === "number" ? v : typeof v === "string" ? Number(v) : 0;
  return Number.isFinite(n) ? n : 0;
}

function party(v: unknown): ActivityParty | null {
  if (!isObj(v)) return null;
  const id = s(v["id"]);
  const name = s(v["name"]) ?? s(v["display_name"]);
  if (!id || !name) return null;
  return { id, short_ref: s(v["short_ref"]) ?? "", display_name: name, role: s(v["role"]) };
}

function lot(v: unknown): ActivityLot | null {
  if (!isObj(v)) return null;
  const id = s(v["id"]);
  if (!id) return null;
  return { id, short_ref: s(v["short_ref"]) ?? "", crop: s(v["crop"]) ?? "", unit: s(v["unit"]) ?? "" };
}

function quantities(v: unknown): QuantityByUnit[] {
  if (!isObj(v)) return [];
  return Object.entries(v)
    .flatMap(([unit, q]) => {
      const quantity = s(q);
      return quantity ? [{ unit, quantity }] : [];
    })
    .sort((a, b) => a.unit.localeCompare(b.unit));
}

/** "340.00" -> "340", "12.50" -> "12.50": rupee rates read the way traders say them. */
export function tidyRate(rate: string | null): string | null {
  if (!rate) return null;
  return rate.replace(/\.00$/, "");
}

export function normaliseItem(raw: unknown): ActivityItem | null {
  if (!isObj(raw)) return null;
  const wireKind = s(raw["kind"]);
  const subtype = s(raw["subtype"]);
  if (!wireKind || !GROUPS.includes(wireKind as ActivityGroup)) return null;
  const group = wireKind as ActivityGroup;
  const kind: ActivityKind = (subtype && SUBTYPE_KIND[subtype]) ?? subtype ?? group;
  const parties = (Array.isArray(raw["parties"]) ? raw["parties"] : []).map(party).filter((p): p is ActivityParty => p !== null);
  const farmer = parties.find((p) => p.role === "farmer") ?? null;
  const buyer = parties.find((p) => p.role === "buyer") ?? null;
  const isSale = group === "sale";
  const detail = isObj(raw["detail"]) ? raw["detail"] : {};
  const lotValue = lot(raw["lot"]);
  const id = s(raw["id"]) ?? s(raw["event_id"]);
  if (!id) return null;
  return {
    id: `${kind}:${id}`,
    kind,
    group,
    at: s(raw["occurred_at"]) ?? "",
    business_date: s(raw["business_date"]),
    receipt_ref: s(raw["short_ref"]),
    draft_id: s(raw["draft_id"]),
    business_event_id: s(raw["event_id"]),
    party: isSale ? farmer : (parties[0] ?? null),
    counterparty: isSale ? buyer : null,
    lot: lotValue,
    quantity: s(raw["quantity"]),
    unit: s(raw["unit"]) ?? (lotValue?.unit || null),
    rate_rupees: tidyRate(s(raw["rate"])),
    price_unit: s(raw["unit"]) ?? (lotValue?.unit || null),
    amount_paise: paiseOrNull(raw["amount_paise"]),
    direction: raw["direction"] === "in" || raw["direction"] === "out" ? raw["direction"] : null,
    mode: s(raw["payment_mode"]),
    source: s(raw["source"]),
    source_channel: s(raw["source_channel"]),
    summary: s(detail["category"]) ?? s(detail["reason"]),
    fee_only: subtype === "fee_only" || detail["deal_mode"] === "fee_only",
    reversed: raw["reversed"] === true,
    detail,
  };
}

function byTime(a: ActivityItem, b: ActivityItem): number {
  return a.at < b.at ? -1 : a.at > b.at ? 1 : 0;
}

/** A settlement's signed net to the farmer (detail.net_paise; amount_paise as fallback). */
export function settlementNet(it: ActivityItem): Paise | null {
  return paiseOrNull(it.detail["net_paise"]) ?? it.amount_paise;
}

export function negatePaise(p: Paise): Paise {
  return (-BigInt(p)).toString();
}

function addPaise(a: Paise, b: Paise | null): Paise {
  return b ? (BigInt(a) + BigInt(b.replace(/^-/, ""))).toString() : a;
}

function addQuantity(list: QuantityByUnit[], unit: string | null, quantity: string | null): void {
  if (!unit || !quantity || !/^\d+(\.\d+)?$/.test(quantity)) return;
  const found = list.find((q) => q.unit === unit);
  if (found) found.quantity = sumDecimals([found.quantity, quantity]);
  else list.push({ unit, quantity });
}

function emptyTotals(): ActivityTotals {
  return {
    arrivals_count: 0,
    quantity_in: [],
    sales_count: 0,
    sales_gross_paise: "0",
    fee_only_count: 0,
    fee_only_value_paise: "0",
    quantity_sold: [],
    collections_paise: "0",
    payouts_paise: "0",
    advances_paise: "0",
    costs_paise: "0",
    commission_paise: "0",
    settlements_count: 0,
    settlements_net_paise: "0",
  };
}

/** Totals from the listed items. Reversed records are left out, as the server does. */
export function deriveTotals(items: readonly ActivityItem[]): ActivityTotals {
  const t = emptyTotals();
  for (const it of items) {
    if (it.reversed) continue;
    switch (it.kind) {
      case "lot_intake":
        t.arrivals_count += 1;
        addQuantity(t.quantity_in, it.unit, it.quantity);
        break;
      case "arrival":
        addQuantity(t.quantity_in, it.unit, it.quantity);
        break;
      case "sale":
        t.sales_count += 1;
        if (it.fee_only) {
          t.fee_only_count += 1;
          t.fee_only_value_paise = addPaise(t.fee_only_value_paise, it.amount_paise);
        } else t.sales_gross_paise = addPaise(t.sales_gross_paise, it.amount_paise);
        addQuantity(t.quantity_sold, it.unit, it.quantity);
        break;
      case "collection":
        if (it.mode !== "party_credit") t.collections_paise = addPaise(t.collections_paise, it.amount_paise);
        break;
      case "payout":
        t.payouts_paise = addPaise(t.payouts_paise, it.amount_paise);
        break;
      case "advance":
        t.advances_paise = addPaise(t.advances_paise, it.amount_paise);
        break;
      case "cost_payment":
        t.costs_paise = addPaise(t.costs_paise, it.amount_paise);
        break;
      case "settlement":
        t.settlements_count += 1;
        t.settlements_net_paise = (BigInt(t.settlements_net_paise) + BigInt(settlementNet(it) ?? "0")).toString();
        break;
    }
  }
  return t;
}

/** Server totals cover the whole day; counts the server does not send are derived from the items. */
export function mergeTotals(raw: unknown, items: readonly ActivityItem[]): ActivityTotals {
  const derived = deriveTotals(items);
  if (!isObj(raw)) return derived;
  const salesValue = paise(raw["sales_value_paise"]);
  const feeOnlyValue = paise(raw["fee_only_value_paise"]);
  return {
    ...derived,
    arrivals_count: count(raw["arrivals_count"]),
    quantity_in: quantities(raw["arrival_quantity_by_unit"]),
    sales_count: count(raw["sales_count"]),
    sales_gross_paise: (BigInt(salesValue) - BigInt(feeOnlyValue)).toString(),
    fee_only_value_paise: feeOnlyValue,
    collections_paise: paise(raw["collected_paise"]),
    payouts_paise: paise(raw["paid_out_paise"]),
    advances_paise: (BigInt(paise(raw["advances_paise"])) + BigInt(paise(raw["intake_advances_paise"]))).toString(),
    costs_paise: paise(raw["costs_paise"]),
    commission_paise: paise(raw["commission_paise"]),
  };
}

export function moneyOutPaise(t: ActivityTotals): Paise {
  return (BigInt(t.payouts_paise) + BigInt(t.advances_paise) + BigInt(t.costs_paise)).toString();
}

interface Page {
  date: string | null;
  day_status: string | null;
  items: ActivityItem[];
  totals: unknown;
  next_cursor: string | null;
  lot_id: string | null;
  party_id: string | null;
}

export function parsePage(raw: unknown): Page {
  const r = isObj(raw) ? raw : {};
  return {
    date: s(r["date"]),
    day_status: s(r["day_status"]),
    items: (Array.isArray(r["items"]) ? r["items"] : []).map(normaliseItem).filter((it): it is ActivityItem => it !== null),
    totals: r["totals"],
    next_cursor: s(r["next_cursor"]),
    lot_id: s(r["lot_id"]),
    party_id: s(r["party_id"]),
  };
}

export function normaliseActivity(raw: unknown, date: string): DayActivity {
  const page = parsePage(raw);
  const items = [...page.items].sort(byTime);
  return { date: page.date ?? date, day_status: page.day_status, items, totals: mergeTotals(page.totals, items), complete: true, restricted: false };
}

export const GROUP_ORDER: ActivityGroup[] = ["arrival", "sale", "money", "lot", "correction", "day"];

export const viewsKeys = {
  /** s23's confirm handlers invalidate ["views", ws], which refreshes every read-only section at once. */
  all: (ws: string) => ["views", ws] as const,
  day: (ws: string, date: string, kind: ActivityFilter) => ["views", ws, "activity", date, kind] as const,
};

export const POLL_MS = 4_000;
const PAGE_LIMIT = 200;
const MAX_PAGES = 10;

/** The feed lives under the workspace the layout already loaded, so a 404/405 here means a server without it. */
function routeMissing(error: unknown): boolean {
  return isApiError(error) && (error.status === 405 || error.status === 404);
}

function forbidden(error: unknown): boolean {
  return isApiError(error) && error.status === 403;
}

async function fetchAllPages(workspaceId: string, params: Record<string, string>): Promise<{ first: Page; items: ActivityItem[] }> {
  let first: Page | null = null;
  const items: ActivityItem[] = [];
  let cursor: string | null = null;
  for (let i = 0; i < MAX_PAGES; i += 1) {
    const search = new URLSearchParams({ ...params, limit: String(PAGE_LIMIT) });
    if (cursor) search.set("cursor", cursor);
    const raw = await apiRequest<unknown>(`/api/workspaces/${encodeURIComponent(workspaceId)}/activity?${search.toString()}`, { workspaceId });
    const page = parsePage(raw);
    first ??= page;
    items.push(...page.items);
    cursor = page.next_cursor;
    if (!cursor) break;
  }
  return { first: first ?? parsePage(null), items: items.sort(byTime) };
}

function kolkataDate(ts: string): string {
  const d = new Date(ts);
  return Number.isNaN(d.getTime()) ? "" : todayInKolkata(d);
}

/** Without the feed, the arrivals part of the day can still be rebuilt from lots. */
export function arrivalsFromLots(lots: readonly Lot[], date: string): ActivityItem[] {
  const out: ActivityItem[] = [];
  for (const l of lots) {
    l.arrivals.forEach((a, i) => {
      if (kolkataDate(a.confirmed_at) !== date) return;
      out.push({
        id: `arrival:${a.id}`,
        kind: i === 0 ? "lot_intake" : "arrival",
        group: "arrival",
        at: a.confirmed_at,
        business_date: date,
        receipt_ref: a.receipt_ref,
        draft_id: null,
        business_event_id: null,
        party: { id: l.farmer.id, short_ref: l.farmer.short_ref, display_name: l.farmer.display_name, role: "farmer" },
        counterparty: null,
        lot: { id: l.id, short_ref: l.short_ref, crop: l.crop, unit: l.unit },
        quantity: a.quantity,
        unit: l.unit,
        rate_rupees: null,
        price_unit: null,
        amount_paise: null,
        direction: null,
        mode: null,
        source: null,
        source_channel: null,
        summary: null,
        fee_only: false,
        reversed: false,
        detail: {},
      });
    });
  }
  return out.sort(byTime);
}

export async function fetchActivity(workspaceId: string, date: string, kind: ActivityFilter = ""): Promise<DayActivity> {
  try {
    const { first, items } = await fetchAllPages(workspaceId, kind ? { date, kind } : { date });
    return { date: first.date ?? date, day_status: first.day_status, items, totals: mergeTotals(first.totals, items), complete: true, restricted: false };
  } catch (error) {
    if (!routeMissing(error) && !forbidden(error)) throw error;
    const lots = await api.lots(workspaceId);
    const items = kind && kind !== "arrival" ? [] : arrivalsFromLots(lots.items, date);
    return { date, day_status: null, items, totals: deriveTotals(items), complete: false, restricted: forbidden(error) };
  }
}

export function useActivity(workspaceId: string, date: string, kind: ActivityFilter = "") {
  return useQuery({
    queryKey: viewsKeys.day(workspaceId, date, kind),
    queryFn: () => fetchActivity(workspaceId, date, kind),
    placeholderData: keepPreviousData,
    refetchInterval: POLL_MS,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
    retry: 1,
  });
}

export type ActivityScope = { lot_id: string } | { party_id: string };

/** Every record for one lot or party, across dates (oldest first). Null when the feed is unavailable to this user. */
export async function fetchScopedActivity(workspaceId: string, scope: ActivityScope): Promise<ActivityItem[] | null> {
  try {
    const { first, items } = await fetchAllPages(workspaceId, scope);
    // A server without the filters ignores them and returns today's whole feed; the echo tells them apart.
    const echoed = "lot_id" in scope ? first.lot_id === scope.lot_id : first.party_id === scope.party_id;
    return echoed ? items : null;
  } catch (error) {
    if (routeMissing(error) || forbidden(error) || (isApiError(error) && error.status === 422)) return null;
    throw error;
  }
}

export function useScopedActivity(workspaceId: string, scope: ActivityScope) {
  const [key, id] = "lot_id" in scope ? ["lot", scope.lot_id] : ["party", scope.party_id];
  return useQuery({
    queryKey: [...viewsKeys.all(workspaceId), key, id] as const,
    queryFn: () => fetchScopedActivity(workspaceId, scope),
    refetchInterval: POLL_MS * 2,
    refetchIntervalInBackground: false,
    retry: 1,
  });
}
