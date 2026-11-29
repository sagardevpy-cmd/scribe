const DECIMAL_RE = /^(-)?(\d+)(?:\.(\d+))?$/;

export function sumDecimals(values: readonly string[]): string {
  let scale = 0;
  const parsed: { neg: boolean; whole: string; frac: string }[] = [];
  for (const raw of values) {
    const m = DECIMAL_RE.exec(raw.trim());
    if (!m) continue;
    const frac = m[3] ?? "";
    scale = Math.max(scale, frac.length);
    parsed.push({ neg: m[1] === "-", whole: m[2] ?? "0", frac });
  }
  let total = 0n;
  for (const p of parsed) {
    const v = BigInt(p.whole + p.frac.padEnd(scale, "0"));
    total += p.neg ? -v : v;
  }
  const neg = total < 0n;
  const digits = (neg ? -total : total).toString().padStart(scale + 1, "0");
  const whole = scale ? digits.slice(0, -scale) : digits;
  const frac = scale ? digits.slice(-scale).replace(/0+$/, "") : "";
  return `${neg ? "-" : ""}${whole}${frac ? `.${frac}` : ""}`;
}

export function isZeroDecimal(value: string | null | undefined): boolean {
  return !value || /^-?0*(\.0*)?$/.test(value.trim());
}

export function stockByUnit(lots: readonly { unit: string; available_quantity: string }[]): { unit: string; quantity: string }[] {
  const groups = new Map<string, string[]>();
  for (const lot of lots) {
    if (isZeroDecimal(lot.available_quantity)) continue;
    const list = groups.get(lot.unit) ?? [];
    list.push(lot.available_quantity);
    groups.set(lot.unit, list);
  }
  return [...groups.entries()].map(([unit, qs]) => ({ unit, quantity: sumDecimals(qs) })).sort((a, b) => a.unit.localeCompare(b.unit));
}

const TZ = "Asia/Kolkata";

export function greetingFor(now: Date = new Date()): string {
  const hour = Number(new Intl.DateTimeFormat("en-GB", { timeZone: TZ, hour: "numeric", hourCycle: "h23" }).format(now));
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}

export function longDateKolkata(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-IN", { timeZone: TZ, weekday: "long", day: "numeric", month: "long", year: "numeric" }).format(now);
}

export function countOf(value: unknown): number {
  const n = typeof value === "string" || typeof value === "number" ? Number(value) : 0;
  return Number.isFinite(n) ? n : 0;
}
