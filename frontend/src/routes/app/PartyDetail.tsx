import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "react-router";
import { isApiError } from "../../api/client";
import { api, queryKeys } from "../../api/endpoints";
import type { Party, PartyBalances, PartyBalanceSet } from "../../api/types";
import { PartyIdentity } from "../../components/draft/PreviewParts";
import { Alert, BalanceAmount, Button, Card, KeyValues, LinkButton, Loading, PageTitle } from "../../components/ui";
import { useParty } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";
import { PartyLedger } from "../../features/payments/PartyLedger";

export function PartyDetail() {
  const { partyId = "" } = useParams();
  const ws = useWorkspace();
  const party = useParty(ws.workspaceId, partyId);

  if (party.isPending) return <Loading label="Loading party…" />;
  if (party.isError) {
    return (
      <>
        <PageTitle>Party</PageTitle>
        <Alert tone="error">{isApiError(party.error, "not_found") ? "This party does not exist in this business." : party.error.message}</Alert>
      </>
    );
  }
  return <PartyView party={party.data} />;
}

function PartyView({ party }: { party: Party }) {
  const ws = useWorkspace();
  const queryClient = useQueryClient();
  const balances = useQuery({
    queryKey: queryKeys.partyBalances(ws.workspaceId, party.id),
    queryFn: () => api.partyBalances(ws.workspaceId, party.id),
  });
  const markNone = useMutation({
    mutationFn: () => api.markOpeningNone(ws.workspaceId, party.id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: queryKeys.partyBalances(ws.workspaceId, party.id) }),
  });

  return (
    <>
      <PageTitle>{party.display_name}</PageTitle>
      <Card>
        <PartyIdentity party={party} />
        <KeyValues
          items={[
            { label: "Reference", value: party.short_ref },
            { label: "Other names", value: party.aliases.length ? party.aliases.join(", ") : "None" },
          ]}
        />
      </Card>

      {party.roles.includes("farmer") && ws.can("record_arrivals") ? (
        <LinkButton to={ws.path(`lots/new?farmer=${encodeURIComponent(party.id)}`)} block className="mt-4">
          New lot for {party.display_name}
        </LinkButton>
      ) : null}

      <Card className="mt-4" labelledBy="balances-title">
        <h2 id="balances-title" className="text-lg font-bold">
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
          <div className="mt-3 flex flex-col gap-2">
            <Alert tone="warning" live={false} title="Earlier balance: not recorded (unknown)">
              We do not know what was owed before this person was added. The amounts above only include entries made in
              TradeScribe.
            </Alert>
            {ws.can("manage_parties") ? (
              <>
                <LinkButton to={ws.path(`parties/${party.id}/opening`)} variant="secondary" block>
                  Record an earlier balance
                </LinkButton>
                <Button variant="secondary" block onClick={() => markNone.mutate()} loading={markNone.isPending} loadingText="Saving…">
                  There was no earlier balance
                </Button>
                {markNone.error ? <Alert tone="error">{markNone.error.message}</Alert> : null}
              </>
            ) : null}
          </div>
        ) : null}
        {balances.data?.opening_status === "known" && ws.can("manage_parties") ? (
          <LinkButton to={ws.path(`parties/${party.id}/opening`)} variant="ghost" className="mt-2">
            Record another earlier balance
          </LinkButton>
        ) : null}
      </Card>

      <PartyLedger party={party} />

      {ws.can("merge_parties") ? (
        <LinkButton to={ws.path(`parties/${party.id}/merge`)} variant="ghost" className="mt-4">
          Merge duplicate…
        </LinkButton>
      ) : null}
    </>
  );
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
      <p className="mt-1 text-sm text-stone-600">Earlier balance: {balances.opening_status === "known" ? "recorded" : "unknown"}</p>
    </div>
  );
}
