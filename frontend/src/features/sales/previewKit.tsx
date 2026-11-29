import type { ReactNode } from "react";
import { PartyIdentity } from "../../components/draft/PreviewParts";
import { LenaDenaAmount } from "../../components/app/LenaDenaAmount";
import { Amount, KeyValues, RefBadge } from "../../components/ui";
import { paiseSign } from "../../lib/money";
import { formatQuantity } from "../../lib/decimal";
import { str } from "../../lib/payload";
import { obj, paise, toUsForKey, type Rec } from "./previewData";

/** Never renders a minus: a negative balance shows as its amount plus लेना है / देना है for that key. */
export function SafeAmount({ k, value, size = "md" }: { k: string; value: string | null | undefined; size?: "sm" | "md" | "lg" | "xl" }) {
  if (value && paiseSign(value) < 0) return <LenaDenaAmount toUsPaise={toUsForKey(k, value)} size={size === "xl" ? "lg" : size} />;
  return <Amount paise={value} size={size} />;
}

export interface PaiseRow {
  key: string;
  label: string;
  emphasis?: boolean;
}

export function PaiseRows({ source, rows, testPrefix }: { source: Rec; rows: PaiseRow[]; testPrefix?: string }) {
  const items = rows
    .filter((r) => paise(source[r.key]) !== null)
    .map((r) => ({
      label: r.label,
      value: (
        <span data-testid={testPrefix ? `${testPrefix}-${r.key}` : undefined}>
          <SafeAmount k={r.key} value={paise(source[r.key])} size={r.emphasis ? "lg" : "md"} />
        </span>
      ),
    }));
  if (!items.length) return null;
  return <KeyValues items={items} />;
}

export function PartyBlock({ label, party }: { label: string; party: unknown }) {
  const p = obj(party);
  if (!p) return null;
  return (
    <div className="mt-2">
      <p className="text-sm font-semibold text-stone-600">{label}</p>
      <PartyIdentity party={p} compact />
    </div>
  );
}

export function LotLine({ lot, unit }: { lot: unknown; unit?: string | null }) {
  const l = obj(lot);
  if (!l) return null;
  const farmer = obj(l["farmer"]);
  return (
    <p className="mt-2 flex flex-wrap items-center gap-2">
      <span className="text-sm font-semibold text-stone-600">Lot</span>
      {str(l["short_ref"]) ? <RefBadge>{str(l["short_ref"])}</RefBadge> : null}
      <span className="font-semibold">{str(l["crop"]) ?? ""}</span>
      {farmer ? (
        <span className="text-stone-700">
          · {str(farmer["display_name"])} {str(farmer["short_ref"]) ? `(${str(farmer["short_ref"])})` : ""}
        </span>
      ) : null}
      {str(l["available_quantity"]) ? <span className="text-sm text-stone-700">· {formatQuantity(str(l["available_quantity"]), unit ?? str(l["unit"]))} available</span> : null}
    </p>
  );
}

export function BeforeAfter({ label, before, after, testId }: { label: string; before: ReactNode; after: ReactNode; testId?: string }) {
  return (
    <div className="rounded-xl bg-stone-100 p-3" data-testid={testId}>
      <p className="text-sm font-semibold text-stone-700">{label}</p>
      <div className="mt-1 grid grid-cols-[1fr_auto_1fr] items-center gap-2 text-center">
        <div>
          <p className="text-xs text-stone-600">Now</p>
          <p className="tabular text-xl font-bold" data-testid={testId ? `${testId}-before` : undefined}>
            {before}
          </p>
        </div>
        <span aria-hidden="true" className="text-xl text-stone-500">
          →
        </span>
        <div>
          <p className="text-xs text-stone-600">After you confirm</p>
          <p className="tabular text-xl font-bold text-brand-800" data-testid={testId ? `${testId}-after` : undefined}>
            {after}
          </p>
        </div>
      </div>
    </div>
  );
}

export function FeeList({ fees }: { fees: Rec[] }) {
  if (!fees.length) return null;
  return (
    <ul className="divide-y divide-stone-200" aria-label="Fees and charges">
      {fees.map((f, i) => (
        <li key={i} className="flex items-baseline justify-between gap-3 py-2">
          <span>
            <span className="font-semibold">{str(f["label"]) ?? str(f["category"])?.replace(/_/g, " ") ?? "Charge"}</span>
            {str(f["payer"]) ? <span className="block text-sm text-stone-600">Paid by the {str(f["payer"])}</span> : null}
          </span>
          <Amount paise={paise(f["amount_paise"])} />
        </li>
      ))}
    </ul>
  );
}
