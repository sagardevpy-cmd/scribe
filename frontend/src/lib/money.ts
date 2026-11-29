const PAISE_RE = /^([+-])?(\d+)$/;
const RUPEE_INPUT_RE = /^(\d{1,11})(?:\.(\d{1,2}))?$/;

export function groupIndian(digits: string): string {
  const clean = digits.replace(/^0+(?=\d)/, "");
  if (clean.length <= 3) return clean;
  const last3 = clean.slice(-3);
  let rest = clean.slice(0, -3);
  const groups: string[] = [];
  while (rest.length > 2) {
    groups.unshift(rest.slice(-2));
    rest = rest.slice(0, -2);
  }
  if (rest.length > 0) groups.unshift(rest);
  return `${groups.join(",")},${last3}`;
}

export function isPaiseString(value: string): boolean {
  return PAISE_RE.test(value);
}

export function formatPaise(paise: string | null | undefined, options: { signed?: boolean } = {}): string {
  if (paise == null) return "—";
  const match = PAISE_RE.exec(paise.trim());
  if (!match) return "—";
  const sign = match[1] === "-" ? "-" : "";
  const digits = (match[2] ?? "0").replace(/^0+(?=\d)/, "");
  const padded = digits.padStart(3, "0");
  const rupees = padded.slice(0, -2);
  const fraction = padded.slice(-2);
  const isZero = /^0+$/.test(digits);
  const prefix = isZero ? "" : sign === "-" ? "-" : options.signed ? "+" : "";
  return `${prefix}₹${groupIndian(rupees)}.${fraction}`;
}

export function paiseSign(paise: string | null | undefined): -1 | 0 | 1 {
  if (paise == null) return 0;
  const match = PAISE_RE.exec(paise.trim());
  if (!match || /^0+$/.test(match[2] ?? "0")) return 0;
  return match[1] === "-" ? -1 : 1;
}

export function absPaise(paise: string): string {
  return paise.trim().replace(/^[+-]/, "");
}

export type RupeeParse = { ok: true; paise: string } | { ok: false; error: string };

export function rupeesToPaise(input: string, options: { allowZero?: boolean } = {}): RupeeParse {
  const cleaned = input.trim().replace(/[₹,\s]/g, "");
  if (cleaned === "") return { ok: false, error: "Enter an amount in rupees." };
  const match = RUPEE_INPUT_RE.exec(cleaned);
  if (!match) return { ok: false, error: "Use digits only, with up to 2 decimal places, for example 2000 or 2000.50." };
  const whole = (match[1] ?? "0").replace(/^0+(?=\d)/, "");
  const fraction = (match[2] ?? "").padEnd(2, "0");
  const paise = `${whole}${fraction}`.replace(/^0+(?=\d)/, "");
  if (!options.allowZero && /^0+$/.test(paise)) return { ok: false, error: "Amount must be more than zero." };
  return { ok: true, paise };
}

export function paiseToRupeeInput(paise: string): string {
  const match = PAISE_RE.exec(paise.trim());
  if (!match) return "";
  const padded = (match[2] ?? "0").padStart(3, "0");
  const rupees = padded.slice(0, -2).replace(/^0+(?=\d)/, "");
  const fraction = padded.slice(-2);
  return fraction === "00" ? rupees : `${rupees}.${fraction}`;
}
