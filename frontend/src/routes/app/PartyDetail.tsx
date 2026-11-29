import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router";
import { isApiError } from "../../api/client";
import { api, queryKeys } from "../../api/endpoints";
import type { Party, PartyBalances, PartyBalanceSet } from "../../api/types";
import { netToUs } from "../../components/app/balance";
import { LenaDenaAmount } from "../../components/app/LenaDenaAmount";
import { PartyIdentity } from "../../components/draft/PreviewParts";
import { Alert, BalanceAmount, KeyValues, Loading, PageHeader, Skeleton } from "../../components/ui";
import { PartyLedger } from "../../features/payments/PartyLedger";
import { SpeakEntry } from "../../features/views/parts";
import { RecordHistory } from "../../features/views/RecordHistory";
import { useParty } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";

export function PartyDetail() {
  const { partyId = "" } = useParams();
  const ws = useWorkspace();
  const party = useParty(ws.workspaceId, partyId);

  if (party.isPending) return <Loading label="Loading…" />;
  if (party.isError) {
    return (
      <>
        <PageHeader title="Farmer or buyer" back={{ to: ws.path("parties"), label: "Farmers & Buyers" }} />
        <Alert tone="error">{isApiError(party.error, "not_found") ? "This person does not exist in this business." : party.error.message}</Alert>
      </>
    );
  }
  return <PartyView party={party.data} />;
}

function balanceRows(b: PartyBalanceSet, party: Party) {
  return [
    ...(party.roles.includes("buyer") ? [{ label: "To collect from this buyer", value: <BalanceAmount paise={b.buyer_receivable_paise} negativeLabel="you owe this buyer" /> }] : []),
    ...(party.roles.includes("farmer")
      ? [
          { label: "Owed to this farmer", value: <BalanceAmount paise={b.farmer_payable_paise} negativeLabel="farmer owes you" /> },
          { label: "Advance given to this farmer", value: <BalanceAmount paise={b.farmer_advance_paise} negativeLabel="repaid beyond the advance" /> },
        ]
      : []),
    { label: "Credit held for this party", value: <BalanceAmount paise={b.party_credit_paise} negativeLabel="party owes you" /> },
  ];
}

function BalancesView({ balances, party }: { balances: PartyBalances; party: Party }) {
  const sources = balances.merged_sources ?? [];
  const merged = sources.length > 0 && balances.aggregated_balances;
  return (
    <div data-testid="party-balances">
      {merged ? (
        <>
          <p className="text-sm font-semibold text-stone-700">Total including merged records</p>
          <div data-testid="aggregated-balances">
            <KeyValues items={balanceRows(balances.aggregated_balances!, party)} />
          </div>
          <ul className="mt-2 flex flex-col gap-2" data-testid="merged-sources" aria-label="Merged records">
            {sources.map((src) => (
              <li key={src.party_id} className="rounded-xl bg-stone-100 p-3 text-sm">
                <p className="font-semibold">
                  Includes {src.short_ref}, merged into this record (its history is kept under {src.short_ref})
                </p>
                <KeyValues items={balanceRows(src.balances, party)} />
              </li>
            ))}
          </ul>
          <p className="mt-3 text-sm font-semibold text-stone-700">This record on its own</p>
        </>
      ) : null}
      <KeyValues items={balanceRows(balances.balances, party)} />
    </div>
  );
}

function PartyView({ party }: { party: Party }) {
  const ws = useWorkspace();
  const balances = useQuery({
    queryKey: queryKeys.partyBalances(ws.workspaceId, party.id),
    queryFn: () => api.partyBalances(ws.workspaceId, party.id),
    refetchInterval: 10_000,
  });
  const isFarmer = party.roles.includes("farmer");
  const set = balances.data ? (balances.data.aggregated_balances ?? balances.data.balances) : undefined;
  const firstName = party.display_name.split(" ")[0];

  return (
    <div className="flex flex-col gap-4">
      <PageHeader back={{ to: ws.path("parties"), label: "Farmers & Buyers" }} title={party.display_name} />

      <section aria-labelledby="party-summary-title" className="rounded-xl border border-line bg-white p-4 shadow-card">
        <h2 id="party-summary-title" className="sr-only">
          Summary
        </h2>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <PartyIdentity party={party} />
          <div className="text-right">
            <p className="text-sm text-stone-600">Balance now</p>
            {balances.isPending ? <Skeleton className="h-7 w-28" /> : <LenaDenaAmount toUsPaise={set ? netToUs(set) : "0"} size="lg" testId="party-net-balance" />}
          </div>
        </div>
        {party.aliases.length ? <p className="mt-2 text-sm text-stone-600">Also called: {party.aliases.join(", ")}</p> : null}
      </section>

      <section aria-labelledby="balances-title" className="rounded-xl border border-line bg-white p-4 shadow-card">
        <h2 id="balances-title" className="text-lg font-semibold text-stone-900">
          Balances
        </h2>
        {balances.isPending ? (
          <Loading label="Loading balances…" />
        ) : balances.isError ? (
          <Alert tone="error">{balances.error.message}</Alert>
        ) : (
          <BalancesView balances={balances.data} party={party} />
        )}
        {balances.data?.opening_status === "unknown" ? (
          <div className="mt-3">
            <Alert tone="warning" live={false} title="Earlier balance: not recorded">
              We do not know what was owed before {firstName} was added, so these amounts only include what was recorded in TradeScribe. To add it, tap Speak and
              say, for example, “{firstName} ka purana baaki 6500 hai”.
            </Alert>
          </div>
        ) : null}
      </section>

      {isFarmer ? (
        <div className="flex flex-wrap gap-2">
          {ws.can("record_arrivals") ? <SpeakEntry hint="arrival" label="Speak an arrival" size="sm" /> : null}
          {ws.can("record_payments") ? <SpeakEntry hint="advance" label="Payout or advance" size="sm" /> : null}
          {ws.can("settle") ? <SpeakEntry hint="settle" label="Settle" size="sm" /> : null}
        </div>
      ) : null}

      <RecordHistory scope={{ party_id: party.id }} title={`Everything with ${firstName}`} emptyText="Nothing recorded with this person yet." />

      <PartyLedger party={party} />
    </div>
  );
}
