import { useState } from "react";
import { Link } from "react-router";
import type { Party } from "../../api/types";
import { useDebounced, useParties } from "../../state/queries";
import { PartyIdentity } from "../draft/PreviewParts";
import { Alert, Button, Loading, TextField } from "../ui";

interface Props {
  workspaceId: string;
  value: Party | null;
  onChange: (party: Party | null) => void;
  error?: string | undefined;
  newPartyPath: string;
}

export function FarmerPicker({ workspaceId, value, onChange, error, newPartyPath }: Props) {
  const [q, setQ] = useState("");
  const debounced = useDebounced(q);
  const parties = useParties(workspaceId, debounced, "farmer");
  const items = (parties.data?.items ?? []).slice(0, 10);

  if (value) {
    return (
      <div className="flex flex-col gap-2" id="farmer">
        <p className="text-base font-semibold">Farmer</p>
        <div className="flex flex-col gap-3 rounded-xl border-2 border-brand-800 bg-brand-50 p-3 sm:flex-row sm:items-center sm:justify-between" data-testid="selected-farmer">
          <PartyIdentity party={value} compact />
          <Button variant="secondary" onClick={() => onChange(null)} className="shrink-0">
            Change farmer
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-2">
      <TextField
        id="farmer"
        label="Farmer"
        type="search"
        hint="Search by name, village or phone. Check the village and reference to pick the right person."
        value={q}
        onChange={(e) => setQ(e.target.value)}
        error={error}
        autoComplete="off"
      />
      <div aria-live="polite" aria-busy={parties.isFetching}>
        {parties.isPending ? (
          <Loading label="Searching…" />
        ) : parties.isError ? (
          <Alert tone="error">{parties.error.message}</Alert>
        ) : items.length === 0 ? (
          <p className="text-stone-700">{debounced ? `No farmer matches “${debounced}”.` : "No farmers yet."}</p>
        ) : (
          <ul className="flex flex-col gap-2" aria-label="Matching farmers">
            {items.map((p) => (
              <li key={p.id}>
                <button
                  type="button"
                  onClick={() => onChange(p)}
                  className="flex min-h-14 w-full items-center justify-between gap-3 rounded-xl border-2 border-stone-300 bg-white px-3 py-2 text-left hover:border-brand-800"
                  data-testid="farmer-option"
                >
                  <PartyIdentity party={p} compact />
                  <span className="shrink-0 font-semibold text-brand-900">Choose</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
      <Link to={newPartyPath} className="inline-flex min-h-11 items-center font-semibold text-brand-900 underline underline-offset-4">
        Farmer not listed? Add a new farmer
      </Link>
    </div>
  );
}
