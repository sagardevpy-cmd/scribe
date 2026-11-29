import { useState } from "react";
import type { PartyRole } from "../../api/types";
import { PartyCard } from "../../components/records/PartyCard";
import { Alert, EmptyState, ChoiceGroup, LinkButton, Loading, PageTitle, TextField } from "../../components/ui";
import { useDebounced, useParties } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";

export function PartiesList() {
  const ws = useWorkspace();
  const [q, setQ] = useState("");
  const [role, setRole] = useState<PartyRole | "">("");
  const debounced = useDebounced(q);
  const parties = useParties(ws.workspaceId, debounced, role);
  const items = parties.data?.items ?? [];

  return (
    <>
      <PageTitle
        actions={
          ws.can("manage_parties") ? (
            <LinkButton to={ws.path("parties/new")} icon="plus" className="w-full sm:w-auto">
              Add a farmer or buyer
            </LinkButton>
          ) : null
        }
      >
        Parties
      </PageTitle>
      <div className="flex flex-col gap-3">
        <TextField
          label="Search"
          type="search"
          hint="Name, village, other names or phone digits"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          id="party-search"
          autoComplete="off"
        />
        <ChoiceGroup
          legend="Show"
          name="role-filter"
          value={role === "" ? "all" : role}
          onChange={(v) => setRole(v === "all" ? "" : v)}
          columns={2}
          options={[
            { value: "all" as const, label: "Everyone" },
            { value: "farmer" as const, label: "Farmers" },
            { value: "buyer" as const, label: "Buyers" },
          ]}
        />
      </div>
      <div className="mt-4" aria-live="polite" aria-busy={parties.isFetching}>
        {parties.isPending ? (
          <Loading label="Loading parties…" />
        ) : parties.isError ? (
          <Alert tone="error">{parties.error.message}</Alert>
        ) : items.length === 0 ? (
          <EmptyState icon={debounced ? "search" : "users"} title={debounced ? `No one matches “${debounced}”.` : "No parties yet."}>
            {debounced ? "Try a different spelling, reference or village." : "Add the farmers and buyers you trade with."}
          </EmptyState>
        ) : (
          <>
            <p className="sr-only">{items.length} found</p>
            <ul className="flex flex-col gap-2">
              {items.map((p) => (
                <li key={p.id}>
                  <PartyCard party={p} to={ws.path(`parties/${p.id}`)} />
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </>
  );
}
