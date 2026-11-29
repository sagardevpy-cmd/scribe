import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { isApiError } from "../../api/client";
import { moneyApi, moneyKeys } from "../../api/money";
import type { Party } from "../../api/types";
import type { PartyLedger as Ledger } from "../../api/money";
import { Alert, Card, LinkButton, Loading, RefBadge } from "../../components/ui";
import { accountLabel, formatDate } from "../../lib/format";
import { formatPaise, paiseSign } from "../../lib/money";
import { useWorkspace } from "../../state/workspace";

export function PartyLedger({ party }: { party: Party }) {
  const ws = useWorkspace();
  const ledger = useQuery({
    queryKey: moneyKeys.ledger(ws.workspaceId, party.id),
    queryFn: () => moneyApi.partyLedger(ws.workspaceId, party.id),
  });
  const isBuyer = party.roles.includes("buyer");
  const isFarmer = party.roles.includes("farmer");
  const enc = encodeURIComponent(party.id);

  return (
    <>
      <div className="mt-4 flex flex-col gap-2 sm:flex-row sm:flex-wrap">
        {isBuyer && ws.can("record_payments") ? (
          <LinkButton to={ws.path(`money/collection/new?buyer=${enc}`)} variant="secondary">
            Money received
          </LinkButton>
        ) : null}
        {isFarmer && ws.can("record_payments") ? (
          <>
            <LinkButton to={ws.path(`money/payout/new?farmer=${enc}`)} variant="secondary">
              Pay farmer
            </LinkButton>
            <LinkButton to={ws.path(`money/advance/new?farmer=${enc}`)} variant="secondary">
              New advance
            </LinkButton>
            {ws.can("settle") ? (
              <LinkButton to={ws.path(`settlements/farmer-day?farmer=${enc}`)} variant="secondary">
                Settle for a day
              </LinkButton>
            ) : null}
          </>
        ) : null}
        <LinkButton to={ws.path(`statements?party=${enc}&kind=${isBuyer && !isFarmer ? "buyer_statement" : "farmer_daily_patti"}`)} variant="secondary">
          Statement
        </LinkButton>
      </div>
      <Card className="mt-4" labelledBy="ledger-title">
        <h2 id="ledger-title" className="text-lg font-bold">
          Account history
        </h2>
        {ledger.isPending ? (
          <Loading label="Loading history…" />
        ) : ledger.isError ? (
          isApiError(ledger.error) && ledger.error.status === 404 && ledger.error.code !== "not_found" ? (
            <p className="text-stone-700">Account history is not available on this server yet.</p>
          ) : (
            <Alert tone="error">{ledger.error.message}</Alert>
          )
        ) : (
          <LedgerBody ledger={ledger.data} />
        )}
      </Card>
    </>
  );
}

function LedgerBody({ ledger }: { ledger: Ledger }) {
  const ws = useWorkspace();
  const canAmend = ws.can("amend_finalised");
  const allocByPayment = new Map<string, typeof ledger.allocations>();
  for (const a of ledger.allocations.filter((x) => !x.reversed)) allocByPayment.set(a.receipt_ref ?? a.payment_id, [...(allocByPayment.get(a.receipt_ref ?? a.payment_id) ?? []), a]);
  const debtLabel = new Map(ledger.debts.map((d) => [d.debt_id, d.label]));
  const balances = Object.entries(ledger.balances).filter(([, v]) => paiseSign(v) !== 0);
  return (
    <div className="flex flex-col gap-3">
      {balances.length ? (
        <dl className="grid grid-cols-1 gap-1 sm:grid-cols-2" data-testid="ledger-balances">
          {balances.map(([k, v]) => (
            <div key={k} className="flex justify-between gap-2 rounded-lg bg-stone-100 px-3 py-2">
              <dt className="text-stone-700">{accountLabel(k)}</dt>
              <dd className="tabular font-semibold">{formatPaise(v)}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      {ledger.debts.length ? (
        <div>
          <h3 className="font-bold">Still to collect</h3>
          <ul className="divide-y divide-stone-200" data-testid="ledger-debts">
            {ledger.debts.map((d) => (
              <li key={d.debt_id} className="flex flex-wrap justify-between gap-2 py-2">
                <span>
                  {d.label}
                  <span className="block text-sm text-stone-600">{formatDate(d.effective_date)}</span>
                </span>
                <span className="tabular font-semibold">{formatPaise(d.outstanding_paise)}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {ledger.advances.length ? (
        <div>
          <h3 className="font-bold">Advances outstanding</h3>
          <ul className="divide-y divide-stone-200">
            {ledger.advances.map((a) => (
              <li key={a.advance_id} className="flex flex-wrap justify-between gap-2 py-2">
                <span>
                  {a.source === "opening" ? "Opening advance" : "Advance"}
                  <span className="block text-sm text-stone-600">{formatDate(a.effective_date)}</span>
                </span>
                <span className="tabular font-semibold">{formatPaise(a.outstanding_paise)}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <h3 className="font-bold">Entries</h3>
      {ledger.entries.length === 0 ? (
        <p className="text-stone-700">No posted entries yet.</p>
      ) : (
        <ol className="divide-y divide-stone-200" data-testid="party-ledger">
          {ledger.entries.map((e, i) => {
            const allocs = e.receipt_ref ? (allocByPayment.get(e.receipt_ref) ?? []) : [];
            return (
              <li key={e.entry_id ?? `${e.journal_id}-${e.line_no ?? i}`} className="py-2" data-testid="ledger-entry">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <span className="min-w-0">
                    <span className="font-semibold break-words">{e.memo ?? e.event_kind.replace(/_/g, " ")}</span>
                    <span className="flex flex-wrap items-center gap-2 text-sm text-stone-600">
                      {e.receipt_ref ? <RefBadge>{e.receipt_ref}</RefBadge> : null}
                      {formatDate(e.effective_date)} · {accountLabel(e.account)}
                    </span>
                  </span>
                  <span className="text-right">
                    <span className="tabular block font-semibold">
                      {paiseSign(e.debit_paise) ? `Dr ${formatPaise(e.debit_paise)}` : `Cr ${formatPaise(e.credit_paise)}`}
                    </span>
                    <span className="tabular block text-sm text-stone-600">Balance {formatPaise(e.running_balance_paise)}</span>
                  </span>
                </div>
                {canAmend && e.event_kind === "opening_balance" ? (
                  <Link
                    to={ws.path(`amend/opening_balance/${encodeURIComponent(e.business_event_id)}`)}
                    className="inline-flex min-h-11 items-center text-sm font-semibold text-brand-900 underline underline-offset-4"
                    data-testid="ledger-amend"
                  >
                    Correct this
                  </Link>
                ) : null}
                {allocs.length ? (
                  <ul className="mt-1 pl-4 text-sm text-stone-700" aria-label="Applied to">
                    {allocs.map((a) => (
                      <li key={a.id}>
                        Applied {formatPaise(a.amount_paise)} to {debtLabel.get(a.debt_id) ?? "an earlier due"}
                      </li>
                    ))}
                  </ul>
                ) : null}
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
