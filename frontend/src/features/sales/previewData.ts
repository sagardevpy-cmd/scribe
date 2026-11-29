import type { Draft } from "../../api/types";
import { isPaiseString } from "../../lib/money";

export type Rec = Record<string, unknown>;

export function obj(value: unknown): Rec | null {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Rec) : null;
}

export function arr(value: unknown): Rec[] {
  return Array.isArray(value) ? value.filter((v): v is Rec => Boolean(obj(v))) : [];
}

export function paise(value: unknown): string | null {
  if (typeof value === "number" && Number.isInteger(value)) return String(value);
  return typeof value === "string" && isPaiseString(value) ? value : null;
}

export function pv(draft: Draft, key: string): unknown {
  return draft.preview[key] ?? draft.payload[key];
}

/** Keys whose positive value is money we owe (to farmers, credit held, unpaid costs, net payable). */
const OWED_BY_US = /payable|party_credit|credit_|net_paise|net_payable|proceeds|owed_|unapplied/;

/** Express a keyed balance "from our side" (positive = we receive), for lena/dena display. */
export function toUsForKey(key: string, value: string): string {
  if (!OWED_BY_US.test(key)) return value;
  if (value.startsWith("-")) return value.slice(1);
  return /^0+$/.test(value) ? value : `-${value}`;
}
