export const UNITS = ["crate", "peti", "bag", "kg", "quintal"] as const;
export type Unit = (typeof UNITS)[number];

export const WHOLE_UNITS: readonly Unit[] = ["crate", "peti", "bag"];

export const UNIT_LABELS: Record<Unit, { one: string; many: string }> = {
  crate: { one: "crate", many: "crates" },
  peti: { one: "peti", many: "petis" },
  bag: { one: "bag", many: "bags" },
  kg: { one: "kg", many: "kg" },
  quintal: { one: "quintal", many: "quintals" },
};

export function isUnit(value: string): value is Unit {
  return (UNITS as readonly string[]).includes(value);
}

export function isWholeUnit(unit: Unit): boolean {
  return WHOLE_UNITS.includes(unit);
}

const WHOLE_RE = /^\d{1,7}$/;
const DECIMAL_RE = /^\d{1,7}(?:\.\d{1,3})?$/;
const PERCENT_RE = /^\d{1,3}(?:\.\d{1,2})?$/;
const RATE_RE = /^\d{1,7}(?:\.\d{1,2})?$/;

export type DecimalCheck = { ok: true; value: string } | { ok: false; error: string };

function isZeroDecimal(value: string): boolean {
  return /^0+(?:\.0+)?$/.test(value);
}

export function normaliseDecimal(value: string): string {
  const [whole = "0", fraction] = value.split(".");
  const w = whole.replace(/^0+(?=\d)/, "");
  const f = (fraction ?? "").replace(/0+$/, "");
  return f ? `${w}.${f}` : w;
}

export function validateQuantity(input: string, unit: Unit): DecimalCheck {
  const value = input.trim();
  if (value === "") return { ok: false, error: "Enter the quantity." };
  if (isWholeUnit(unit)) {
    if (!WHOLE_RE.test(value)) {
      return { ok: false, error: `${capitalise(UNIT_LABELS[unit].many)} are counted in whole numbers, for example 40.` };
    }
  } else if (!DECIMAL_RE.test(value)) {
    return { ok: false, error: "Use digits with up to 3 decimal places, for example 12.5." };
  }
  if (isZeroDecimal(value)) return { ok: false, error: "Quantity must be more than zero." };
  return { ok: true, value: normaliseDecimal(value) };
}

export function validatePercent(input: string, options: { allowZero?: boolean } = {}): DecimalCheck {
  const value = input.trim();
  if (value === "") return { ok: false, error: "Enter a percent." };
  if (!PERCENT_RE.test(value)) return { ok: false, error: "Use a number like 6 or 2.5 (up to 2 decimal places)." };
  if (!options.allowZero && isZeroDecimal(value)) return { ok: false, error: "Percent must be more than zero." };
  if (compareDecimal(value, "100") > 0) return { ok: false, error: "Percent cannot be more than 100." };
  return { ok: true, value: normaliseDecimal(value) };
}

export function validateRate(input: string): DecimalCheck {
  const value = input.trim().replace(/^₹/, "");
  if (value === "") return { ok: false, error: "Enter the rate in rupees." };
  if (!RATE_RE.test(value)) return { ok: false, error: "Use rupees with up to 2 decimal places, for example 5 or 5.50." };
  if (isZeroDecimal(value)) return { ok: false, error: "Rate must be more than zero." };
  return { ok: true, value: normaliseDecimal(value) };
}

export function compareDecimal(a: string, b: string): -1 | 0 | 1 {
  const [aw = "0", af = ""] = normaliseDecimal(a).split(".");
  const [bw = "0", bf = ""] = normaliseDecimal(b).split(".");
  if (aw.length !== bw.length) return aw.length < bw.length ? -1 : 1;
  if (aw !== bw) return aw < bw ? -1 : 1;
  const len = Math.max(af.length, bf.length);
  const ap = af.padEnd(len, "0");
  const bp = bf.padEnd(len, "0");
  if (ap === bp) return 0;
  return ap < bp ? -1 : 1;
}

export function formatQuantity(quantity: string | null | undefined, unit?: string | null): string {
  if (quantity == null) return "—";
  const q = /^\d+(?:\.\d+)?$/.test(quantity) ? normaliseDecimal(quantity) : quantity;
  if (!unit) return q;
  const label = isUnit(unit) ? (q === "1" ? UNIT_LABELS[unit].one : UNIT_LABELS[unit].many) : unit;
  return `${q} ${label}`;
}

export function capitalise(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}
