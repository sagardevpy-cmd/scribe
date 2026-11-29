import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams } from "react-router";
import { isApiError } from "../../api/client";
import { api, queryKeys } from "../../api/endpoints";
import type { Party, PartyBalances } from "../../api/types";
import { PartyIdentity } from "../../components/draft/PreviewParts";
import { Alert, Amount, Button, Card, KeyValues, LinkButton, Loading, PageTitle } from "../../components/ui";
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

function BalancesView({ balances, party }: { balances: PartyBalances; party: Party }) {
  const b = balances.balances;
  const rows = [
    ...(party.roles.includes("buyer") ? [{ label: "To collect from this buyer", value: <Amount paise={b.buyer_receivable_paise} /> }] : []),
    ...(party.roles.includes("farmer")
      ? [
          { label: "Owed to this farmer", value: <Amount paise={b.farmer_payable_paise} /> },
          { label: "Advance given to this farmer", value: <Amount paise={b.farmer_advance_paise} /> },
        ]
      : []),
    { label: "Credit held for this party", value: <Amount paise={b.party_credit_paise} /> },
  ];
  return (
    <div data-testid="party-balances">
      <KeyValues items={rows} />
      <p className="mt-1 text-sm text-stone-600">Earlier balance: {balances.opening_status === "known" ? "recorded" : "unknown"}</p>
    </div>
  );
}
