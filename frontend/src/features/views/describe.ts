import type { IconName } from "../../components/app/icons";
import { formatQuantity } from "../../lib/decimal";
import { absPaise, formatPaise } from "../../lib/money";
import { LENA_DENA_LABELS, lenaDena } from "../../components/app/balance";
import { negatePaise, settlementNet, type ActivityGroup, type ActivityItem } from "./activity";

export const MODE_LABELS: Record<string, string> = {
  cash: "Cash",
  upi: "UPI",
  bank: "Bank",
  credit: "Udhaar (credit)",
  party_credit: "From credit held",
};

export function modeLabel(mode: string | null | undefined): string | null {
  if (!mode) return null;
  return MODE_LABELS[mode] ?? mode.replace(/_/g, " ");
}

export const GROUP_META: Record<ActivityGroup, { title: string; hindi: string; icon: IconName }> = {
  arrival: { title: "Farmers and lots that came in", hindi: "आवक", icon: "truck" },
  sale: { title: "Sales", hindi: "बिक्री", icon: "cart" },
  money: { title: "Money in and out", hindi: "लेन-देन", icon: "wallet" },
  lot: { title: "Returned, carried and closed lots", hindi: "माल वापसी / आगे", icon: "box" },
  correction: { title: "Corrections", hindi: "सुधार", icon: "draft" },
  day: { title: "Day close", hindi: "दिन बंद", icon: "lock" },
};

const KIND_ICON: Record<string, IconName> = {
  party_create: "userPlus",
  lot_intake: "truck",
  arrival: "truck",
  sale: "cart",
  collection: "arrowDown",
  payout: "arrowUp",
  advance: "arrowUp",
  cost_payment: "arrowUp",
  settlement: "scale",
  return: "undo",
  carry: "forward",
  lot_close: "box",
  correction: "draft",
  day_close: "lock",
};

export function kindIcon(kind: string): IconName {
  return KIND_ICON[kind] ?? "receipt";
}

const COST_LABELS: Record<string, string> = { labour: "labour", transport: "transport" };

function qty(item: ActivityItem): string | null {
  return item.quantity ? formatQuantity(item.quantity, item.unit) : null;
}

function rate(item: ActivityItem): string | null {
  if (!item.rate_rupees) return null;
  const unit = item.price_unit ?? item.unit;
  return `₹${item.rate_rupees}${unit ? ` per ${unit}` : ""}`;
}

function name(p: ActivityItem["party"]): string | null {
  return p?.display_name ?? null;
}

function join(parts: (string | null | undefined | false)[]): string {
  return parts.filter((p): p is string => Boolean(p)).join(" · ");
}

function spaced(parts: (string | null | undefined)[]): string {
  return parts.filter((p): p is string => Boolean(p)).join(" ");
}

export interface ItemText {
  title: string;
  detail: string;
}

/** One readable line per record, built from structured fields; the server summary is the fallback. */
export function describeItem(item: ActivityItem): ItemText {
  const party = name(item.party);
  const counter = name(item.counterparty);
  const crop = item.lot?.crop || null;
  const lotRef = item.lot?.short_ref ? `Lot ${item.lot.short_ref}` : null;
  const receipt = item.receipt_ref ? `Receipt ${item.receipt_ref}` : null;
  const mode = modeLabel(item.mode);
  const fallback = item.summary ?? "Recorded";
  switch (item.kind) {
    case "lot_intake":
    case "arrival": {
      const what = spaced([qty(item), crop]);
      return {
        title: party && what ? `${party} brought ${what}` : fallback,
        detail: join([lotRef, item.kind === "arrival" ? "More of the same lot" : null, receipt]),
      };
    }
    case "sale": {
      const what = spaced([qty(item), crop]);
      const buyer = counter ?? party;
      return {
        title: buyer && what ? `${buyer} bought ${what}` : fallback,
        detail: join([rate(item), counter && party ? `from ${party}` : null, lotRef, item.fee_only ? "Fee-only" : mode]),
      };
    }
    case "collection": {
      const fromSale = typeof item.detail["sale_id"] === "string";
      return { title: party ? `${party} paid` : fallback, detail: join([fromSale ? "Paid at the sale" : null, mode, receipt]) };
    }
    case "payout":
      return { title: party ? `Paid ${party}` : fallback, detail: join([mode, receipt]) };
    case "advance":
      return {
        title: party ? `Advance to ${party}` : fallback,
        detail: join([item.detail["source"] === "lot_intake" ? "Given with the lot" : null, mode, lotRef, receipt]),
      };
    case "cost_payment": {
      const cat = item.summary && COST_LABELS[item.summary] ? COST_LABELS[item.summary] : null;
      return { title: cat ? `Paid ${cat}` : (item.summary ?? "Cost paid"), detail: join([mode, receipt]) };
    }
    case "settlement":
      return { title: party ? spaced(["Settled", lotRef, "for", party]) : fallback, detail: join([crop, receipt]) };
    case "return":
      return { title: party && qty(item) ? `Returned ${qty(item)} to ${party}` : fallback, detail: join([lotRef, crop, receipt]) };
    case "carry":
      return { title: qty(item) ? `Carried ${qty(item)} to the next day` : fallback, detail: join([lotRef, party, crop]) };
    case "lot_close":
      return { title: lotRef ? `${lotRef} closed` : fallback, detail: join([party, crop]) };
    case "day_close":
      return { title: "Day closed", detail: join([receipt]) };
    case "correction": {
      const original = typeof item.detail["original_kind"] === "string" ? item.detail["original_kind"].replace(/_/g, " ") : null;
      const reason = typeof item.detail["reason"] === "string" ? item.detail["reason"] : null;
      const prior = item.detail["prior_period"] === true && typeof item.detail["original_effective_date"] === "string";
      return {
        title: original ? `Correction to a ${original}` : "Correction",
        detail: join([reason, prior ? `Original date ${String(item.detail["original_effective_date"])}` : null, receipt]),
      };
    }
    case "party_merge":
      return { title: "Duplicate records merged", detail: join([party, receipt]) };
    default:
      return { title: fallback, detail: join([party, lotRef, receipt]) };
  }
}

export type AmountTone = "in" | "out" | "neutral";

/**
 * Amount shown on the right of a line: always unsigned. Cash flows carry in/out; a settlement's net
 * carries who owes whom (देना है when the farmer is owed, लेना है when costs exceeded proceeds).
 */
export function itemAmount(item: ActivityItem): { text: string; tone: AmountTone; label: string | null } | null {
  if (item.kind === "settlement") {
    const net = settlementNet(item);
    if (!net) return null;
    const { amount, direction } = lenaDena(negatePaise(net));
    const label = LENA_DENA_LABELS[direction];
    return { text: amount, tone: direction === "lena" ? "in" : direction === "dena" ? "out" : "neutral", label: `${label.hi} · ${label.en}` };
  }
  if (!item.amount_paise) return null;
  return { text: formatPaise(absPaise(item.amount_paise)), tone: item.direction ?? "neutral", label: item.direction };
}

export function itemLink(ws: { path: (p: string) => string }, item: ActivityItem): string | null {
  if (item.draft_id) return ws.path(`drafts/${item.draft_id}`);
  if (item.lot) return ws.path(`lots/${item.lot.id}`);
  if (item.party) return ws.path(`parties/${item.party.id}`);
  return null;
}
