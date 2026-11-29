const TZ = "Asia/Kolkata";

export function todayInKolkata(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
}

export function formatDateTime(ts: string | null | undefined): string {
  if (!ts) return "—";
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return new Intl.DateTimeFormat("en-IN", { timeZone: TZ, day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }).format(d);
}

export function formatTime(ts: string | null | undefined): string {
  if (!ts) return "—";
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return new Intl.DateTimeFormat("en-IN", { timeZone: TZ, hour: "numeric", minute: "2-digit" }).format(d);
}

export function formatDate(date: string | null | undefined): string {
  if (!date) return "—";
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date);
  if (!m) return date;
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]), 12));
  return new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric" }).format(d);
}

export function minutesUntil(ts: string, now: number = Date.now()): number {
  const t = new Date(ts).getTime();
  if (Number.isNaN(t)) return 0;
  return Math.floor((t - now) / 60_000);
}

export const ACCOUNT_LABELS: Record<string, string> = {
  cash: "Cash",
  upi: "UPI",
  bank: "Bank",
  buyer_receivable: "To collect from buyer",
  farmer_payable: "Owed to farmer",
  farmer_advance_receivable: "Advance given to farmer",
  commission_income: "Commission income",
  labour_payable: "Labour to pay",
  transport_payable: "Transport to pay",
  fee_receivable: "Fee to collect",
  party_credit: "Party credit",
  opening_balance_control: "Opening balance (balancing entry)",
};

export function accountLabel(code: string): string {
  return ACCOUNT_LABELS[code] ?? code.replace(/_/g, " ");
}

export const ROLE_PRESET_LABELS: Record<string, { label: string; description: string }> = {
  owner: { label: "Owner", description: "Everything, including settings, team and day close." },
  sales: { label: "Sales munim", description: "Record arrivals, sales and parties." },
  payments: { label: "Payments munim", description: "Sales work plus payments and settlements." },
  trusted: { label: "Trusted munim", description: "Payments work plus correcting finalised records." },
};

export const FIELD_LABELS: Record<string, string> = {
  locality: "Village or locality",
  description: "Distinguishing description",
  display_name: "Name",
  roles: "Role",
  phone: "Phone",
  transport_paise: "Transport amount for this lot",
  labour_flat_paise: "Labour amount for this lot",
  quantity: "Quantity",
  unit: "Unit",
  crop: "Crop",
  farmer_id: "Farmer",
  advance_context: "Advance",
  amount_paise: "Amount",
  "advance_context.amount_paise": "Advance amount",
  effective_date: "Date of the balance",
  source_note: "Where this balance comes from",
  labour_unit: "Labour unit (the lot's unit differs from the labour rate's unit)",
};

export function fieldLabel(field: string): string {
  return FIELD_LABELS[field] ?? field.replace(/_paise$/, "").replace(/_/g, " ");
}
