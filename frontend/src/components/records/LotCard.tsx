import { Link } from "react-router";
import type { Lot } from "../../api/types";
import { formatQuantity } from "../../lib/decimal";
import { RefBadge } from "../ui";

export function LotCard({ lot, to }: { lot: Lot; to: string }) {
  return (
    <Link
      to={to}
      className="flex min-h-16 items-center justify-between gap-3 rounded-2xl border border-stone-200 bg-white px-4 py-3 shadow-sm hover:border-brand-700"
      data-testid="lot-card"
    >
      <span className="min-w-0">
        <span className="flex flex-wrap items-center gap-2">
          <RefBadge>{lot.short_ref}</RefBadge>
          <span className="font-bold">{lot.crop}</span>
        </span>
        <span className="mt-0.5 block truncate text-sm text-stone-700">
          {lot.farmer.display_name} · {lot.farmer.short_ref}
        </span>
      </span>
      <span className="shrink-0 text-right">
        <span className="tabular block text-xl font-bold" data-testid="lot-available">
          {formatQuantity(lot.available_quantity, lot.unit)}
        </span>
        <span className="block text-xs text-stone-600">available</span>
      </span>
    </Link>
  );
}
