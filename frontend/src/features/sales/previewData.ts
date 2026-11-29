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
