import { useState } from "react";
import { LotCard } from "../../components/records/LotCard";
import { Alert, LinkButton, Loading, PageTitle, TextField } from "../../components/ui";
import { useDebounced, useLots } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";

export function LotsList() {
  const ws = useWorkspace();
  const [q, setQ] = useState("");
  const debounced = useDebounced(q);
  const lots = useLots(ws.workspaceId, debounced);
  const items = lots.data?.items ?? [];
  return (
    <>
      <PageTitle>Lots</PageTitle>
      {ws.can("record_arrivals") ? (
        <LinkButton to={ws.path("lots/new")} block className="mb-4">
          New lot arrival
        </LinkButton>
      ) : null}
      <TextField label="Search lots" type="search" hint="Lot reference, farmer or crop" value={q} onChange={(e) => setQ(e.target.value)} id="lot-search" autoComplete="off" />
      <div className="mt-4" aria-live="polite" aria-busy={lots.isFetching}>
        {lots.isPending ? (
          <Loading label="Loading lots…" />
        ) : lots.isError ? (
          <Alert tone="error">{lots.error.message}</Alert>
        ) : items.length === 0 ? (
          <p className="text-stone-700">{debounced ? `No lots match “${debounced}”.` : "No lots yet."}</p>
        ) : (
          <ul className="flex flex-col gap-2">
            {items.map((lot) => (
              <li key={lot.id}>
                <LotCard lot={lot} to={ws.path(`lots/${lot.id}`)} />
              </li>
            ))}
          </ul>
        )}
      </div>
    </>
  );
}
