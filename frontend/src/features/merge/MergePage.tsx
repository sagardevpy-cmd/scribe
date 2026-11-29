import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { queryKeys } from "../../api/endpoints";
import { s4api, type MergeImpact, type PartyBalanceSet } from "../../api/s4";
import type { Draft, Party, Receipt } from "../../api/types";
import { PartyIdentity } from "../../components/draft/PreviewParts";
import { Alert, Amount, Button, Card, Loading, PageTitle, RefBadge, TextField } from "../../components/ui";
import { useDebounced, useParties, useParty } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";
import { DraftPanel } from "../dayclose/DraftPanel";
import { errorText } from "../dayclose/errors";

export function MergePage() {
  const { partyId = "" } = useParams();
  const ws = useWorkspace();
  const source = useParty(ws.workspaceId, partyId);
  if (!ws.can("merge_parties")) {
    return (
      <>
        <PageTitle>Merge duplicate</PageTitle>
        <Alert tone="info" live={false} title="Only the owner can merge parties">
          Merging changes which records belong together. Ask the owner to review and merge duplicates.
        </Alert>
      </>
    );
  }
  if (source.isPending) return <Loading />;
  if (source.isError) return <Alert tone="error">{errorText(source.error)}</Alert>;
  return <MergeFlow source={source.data} />;
}

function MergeFlow({ source }: { source: Party }) {
  const ws = useWorkspace();
  const [q, setQ] = useState("");
  const debounced = useDebounced(q);
  const list = useParties(ws.workspaceId, debounced, "");
  const [target, setTarget] = useState<Party | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [receipt, setReceipt] = useState<Receipt | null>(null);
  const start = useMutation({ mutationFn: (t: Party) => s4api.mergeDraft(ws.workspaceId, source.id, t.id), onSuccess: setDraft });

  if (receipt) {
    return (
      <>
        <PageTitle>Merged</PageTitle>
        <Alert tone="success" title="Saved">
          {receipt.summary} <RefBadge>{receipt.short_ref}</RefBadge>
        </Alert>
        <p className="mt-2 text-stone-700">Original references, receipts and documents are kept and point to the merged party.</p>
        {target ? (
          <Link to={ws.path(`parties/${target.id}`)} className="mt-2 inline-flex min-h-11 items-center font-semibold text-brand-900 underline underline-offset-4">
            Open {target.display_name}
          </Link>
        ) : null}
      </>
    );
  }

  const candidates = (list.data?.items ?? []).filter((p) => p.id !== source.id);
  const impact = impactOf(draft);

  return (
    <>
      <PageTitle sub="Merging never happens automatically. History is preserved; nothing is rewritten.">Merge duplicate</PageTitle>
      <Card labelledBy="merge-source">
        <h2 id="merge-source" className="text-sm font-bold text-stone-600 uppercase">
          Duplicate (will be merged)
        </h2>
        <PartyIdentity party={source} compact />
      </Card>

      {draft && target ? (
        <div className="mt-4">
          <DraftPanel
            draft={draft}
            title={`Merge into ${target.display_name}`}
            confirmLabel="Confirm merge"
            danger
            onDraftChange={setDraft}
            onCancelled={() => setDraft(null)}
            invalidate={[[...queryKeys.partiesAll(ws.workspaceId)], [...queryKeys.party(ws.workspaceId, source.id)], [...queryKeys.party(ws.workspaceId, target.id)]]}
            onDone={setReceipt}
          >
            <div className="rounded-xl border border-stone-300 p-3">
              <h3 className="text-sm font-bold text-stone-600 uppercase">Keep this party</h3>
              <PartyIdentity party={target} compact />
            </div>
            {impact ? (
              <div data-testid="merge-impact">
                <h3 className="font-bold">What is affected</h3>
                <ul className="list-disc pl-5">
                  {impact.lots !== undefined ? <li>{impact.lots} lots</li> : null}
                  {impact.sales !== undefined ? <li>{impact.sales} sales</li> : null}
                  {impact.payments !== undefined ? <li>{impact.payments} payments</li> : null}
                  {(impact.balances_moved ?? []).map((b, i) => (
                    <li key={`bm-${i}`}>
                      {b.label}: <Amount paise={b.amount_paise} size="sm" />
                    </li>
                  ))}
                  {impact.journal_lines !== undefined ? <li>{impact.journal_lines} ledger lines (kept as recorded, resolved to the kept party)</li> : null}
                  {impact.opening_entries !== undefined ? <li>{impact.opening_entries} earlier-balance entries</li> : null}
                  {impact.roles_added_to_target?.length ? <li>Kept party also becomes: {impact.roles_added_to_target.join(", ")}</li> : null}
                </ul>
                {impact.open_drafts ? (
                  <Alert tone="warning" live={false} title={`${impact.open_drafts} open draft(s) involve the duplicate`}>
                    Confirm or cancel those drafts first. The merge cannot be confirmed while they are open.
                  </Alert>
                ) : null}
                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  <BalanceTable title={`Duplicate: ${source.display_name}`} balances={impact.source_balances} />
                  <BalanceTable title={`Kept: ${target.display_name}`} balances={impact.target_balances} />
                </div>
              </div>
            ) : null}
          </DraftPanel>
        </div>
      ) : (
        <Card className="mt-4" labelledBy="merge-target">
          <h2 id="merge-target" className="text-lg font-bold">
            Which party should it be merged into?
          </h2>
          <TextField label="Search parties" value={q} onChange={(e) => setQ(e.target.value)} type="search" />
          {list.isPending ? (
            <Loading />
          ) : candidates.length === 0 ? (
            <p className="mt-2 text-stone-700">No other parties match.</p>
          ) : (
            <ul className="mt-3 flex flex-col gap-2">
              {candidates.slice(0, 20).map((p) => (
                <li key={p.id}>
                  <button
                    type="button"
                    onClick={() => setTarget(p)}
                    aria-pressed={target?.id === p.id}
                    className={`flex min-h-12 w-full flex-col items-start rounded-xl border-2 px-3 py-2 text-left ${target?.id === p.id ? "border-brand-800 bg-brand-50" : "border-stone-300 bg-white"}`}
                  >
                    <PartyIdentity party={p} compact />
                  </button>
                </li>
              ))}
            </ul>
          )}
          {start.error ? (
            <div className="mt-3">
              <Alert tone="error">{errorText(start.error)}</Alert>
            </div>
          ) : null}
          <Button className="mt-4" block disabled={!target} onClick={() => target && start.mutate(target)} loading={start.isPending} loadingText="Checking impact…">
            Preview merge
          </Button>
        </Card>
      )}
    </>
  );
}

const BALANCE_LABELS: [keyof PartyBalanceSet, string][] = [
  ["buyer_receivable_paise", "To collect (buyer)"],
  ["farmer_payable_paise", "Owed to farmer"],
  ["farmer_advance_paise", "Advance given"],
  ["party_credit_paise", "Credit held"],
];

function BalanceTable({ title, balances }: { title: string; balances: PartyBalanceSet | undefined }) {
  return (
    <div className="rounded-xl border border-stone-300 p-3">
      <h4 className="text-sm font-bold break-words">{title}</h4>
      {balances ? (
        <dl className="mt-1 text-sm">
          {BALANCE_LABELS.map(([key, label]) => (
            <div key={key} className="flex justify-between gap-2">
              <dt className="text-stone-600">{label}</dt>
              <dd>
                <Amount paise={balances[key]} size="sm" />
              </dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="text-sm text-stone-600">Not provided</p>
      )}
    </div>
  );
}

function impactOf(draft: Draft | null): MergeImpact | null {
  const raw: unknown = draft?.preview["impact"];
  if (!raw || typeof raw !== "object") return null;
  const impact: MergeImpact = raw;
  return impact;
}
