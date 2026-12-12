import { Link } from "react-router";
import type { Lot } from "../../api/types";
import { formatQuantity } from "../../lib/decimal";
import { RefBadge } from "../ui";

export function LotCard({ lot, to }: { lot: Lot; to: string }) {
  return (
    <Link
      to={to}
      className="group lift press focus-ring flex min-h-16 items-center justify-between gap-3 rounded-card border border-line bg-white px-3.5 py-3 shadow-card transition-colors hover:border-brand-300 sm:px-4"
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
