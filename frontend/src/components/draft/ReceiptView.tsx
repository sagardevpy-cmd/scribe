import { Link } from "react-router";
import type { Receipt } from "../../api/types";
import { formatQuantity } from "../../lib/decimal";
import { formatDateTime } from "../../lib/format";
import { useWorkspace } from "../../state/workspace";
import { Card, LinkButton, RefBadge } from "../ui";

export function ReceiptView({ receipt }: { receipt: Receipt }) {
  const ws = useWorkspace();
  const party = receipt.result.party;
  const lot = receipt.result.lot;
  return (
    <Card className="animate-fade-up relative overflow-hidden border-brand-600 shadow-raised" labelledBy="receipt-title">
      <span className="absolute inset-x-0 top-0 h-1.5 bg-gradient-to-r from-brand-700 via-brand-500 to-saffron" aria-hidden="true" />
      <div className="flex items-start gap-3 pt-1">
        <span className="animate-pop mt-0.5 flex size-11 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-brand-600 to-brand-800 text-white shadow-brand ring-4 ring-brand-50" aria-hidden="true">
          <svg viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
            <path d="M5 12l5 5 9-11" />
          </svg>
        </span>
        <div className="min-w-0">
          <h2 id="receipt-title" className="text-xl font-bold text-brand-900">
            Saved
          </h2>
          <p className="flex flex-wrap items-center gap-2 text-stone-700">
            Receipt <RefBadge>{receipt.short_ref}</RefBadge>
            <span className="text-sm">{formatDateTime(receipt.created_at)}</span>
          </p>
        </div>
      </div>
      <p className="mt-3 border-t border-dashed border-line-strong pt-3 text-lg leading-snug font-medium text-stone-900">{receipt.summary}</p>

      {party ? (
        <p className="mt-3">
          <Link to={ws.path(`parties/${party.id}`)} className="inline-flex min-h-11 items-center gap-2 font-semibold text-brand-900 underline underline-offset-4">
            {party.display_name} <RefBadge>{party.short_ref}</RefBadge>
          </Link>
        </p>
      ) : null}
      {lot ? (
        <div className="mt-3 rounded-card bg-brand-50 p-3 ring-1 ring-brand-100">
          <p className="flex flex-wrap items-center gap-2">
            Lot <RefBadge>{lot.short_ref}</RefBadge> · {lot.crop}
          </p>
          <p className="mt-1 text-2xl font-bold tabular" data-testid="receipt-available">
            {formatQuantity(lot.available_quantity, lot.unit)} available
          </p>
        </div>
      ) : null}

      <div className="mt-4 flex flex-col gap-2 sm:flex-row sm:flex-wrap">
        {lot ? (
          <LinkButton to={ws.path(`lots/${lot.id}`)} variant="secondary">
            Open lot {lot.short_ref}
          </LinkButton>
        ) : null}
        {party ? (
          <LinkButton to={ws.path(`parties/${party.id}`)} variant="secondary">
            Open {party.display_name}
          </LinkButton>
        ) : null}
        <LinkButton to={ws.path()} variant="ghost">
          Back to home
        </LinkButton>
      </div>
    </Card>
  );
}
