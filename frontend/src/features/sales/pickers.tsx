import { useState } from "react";
import { Link } from "react-router";
import type { Lot, Party, PartyRole } from "../../api/types";
import { PartyIdentity } from "../../components/draft/PreviewParts";
import { Alert, Button, Loading, RefBadge, TextField } from "../../components/ui";
import { compareDecimal, formatQuantity } from "../../lib/decimal";
import { useDebounced, useLots, useParties } from "../../state/queries";

interface PartyPickerProps {
  id: string;
  label: string;
  role: PartyRole;
  workspaceId: string;
  value: Party | null;
  onChange: (party: Party | null) => void;
  error?: string | undefined;
  newPartyPath?: string;
}

export function PartyPicker({ id, label, role, workspaceId, value, onChange, error, newPartyPath }: PartyPickerProps) {
  const [q, setQ] = useState("");
  const debounced = useDebounced(q);
  const parties = useParties(workspaceId, debounced, role);
  const items = (parties.data?.items ?? []).slice(0, 10);
  const sameName = (name: string) => items.filter((p) => p.display_name.toLowerCase() === name.toLowerCase()).length > 1;

  if (value) {
    return (
      <div className="flex flex-col gap-2" id={id}>
        <p className="text-base font-semibold">{label}</p>
        <div className="flex flex-col gap-3 rounded-xl border-2 border-brand-800 bg-brand-50 p-3 sm:flex-row sm:items-center sm:justify-between" data-testid={`selected-${role}`}>
          <PartyIdentity party={value} compact />
          <Button variant="secondary" onClick={() => onChange(null)} className="shrink-0">
            Change
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-2">
      <TextField
        id={id}
        label={label}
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
          <p className="text-stone-700">{debounced ? `No ${role} matches “${debounced}”.` : `No ${role}s yet.`}</p>
        ) : (
          <ul className="flex flex-col gap-2" aria-label={`Matching ${role}s`}>
            {items.map((p) => (
              <li key={p.id}>
                <button
                  type="button"
                  onClick={() => onChange(p)}
                  className="flex min-h-14 w-full items-center justify-between gap-3 rounded-xl border-2 border-stone-300 bg-white px-3 py-2 text-left hover:border-brand-800"
                  data-testid={`${role}-option`}
                >
                  <span className="min-w-0">
                    <PartyIdentity party={p} compact />
                    {sameName(p.display_name) ? <span className="text-sm font-semibold text-amber-900">Same name as another {role} — check the village and reference</span> : null}
                  </span>
                  <span className="shrink-0 font-semibold text-brand-900">Choose</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
      {newPartyPath ? (
        <Link to={newPartyPath} className="inline-flex min-h-11 items-center font-semibold text-brand-900 underline underline-offset-4">
          Not listed? Add a new {role}
        </Link>
      ) : null}
    </div>
  );
}

interface LotPickerProps {
  id: string;
  workspaceId: string;
  value: Lot | null;
  onChange: (lot: Lot | null) => void;
  error?: string | undefined;
  requireStock?: boolean;
  farmerId?: string | undefined;
  label?: string;
}

export function LotPicker({ id, workspaceId, value, onChange, error, requireStock = true, farmerId, label = "Lot" }: LotPickerProps) {
  const [q, setQ] = useState("");
  const debounced = useDebounced(q);
  const lots = useLots(workspaceId, debounced, "open");
  const items = (lots.data?.items ?? [])
    .filter((l) => l.status === "open" || !requireStock)
    .filter((l) => !requireStock || compareDecimal(l.available_quantity, "0") > 0)
    .filter((l) => !farmerId || l.farmer.id === farmerId)
    .slice(0, 12);

  if (value) {
    return (
      <div className="flex flex-col gap-2" id={id}>
        <p className="text-base font-semibold">{label}</p>
        <div className="flex flex-col gap-3 rounded-xl border-2 border-brand-800 bg-brand-50 p-3 sm:flex-row sm:items-center sm:justify-between" data-testid="selected-lot">
          <LotSummary lot={value} />
          <Button variant="secondary" onClick={() => onChange(null)} className="shrink-0">
            Change lot
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-2">
      <TextField
        id={id}
        label={label}
        type="search"
        hint="Search by farmer, crop or lot reference. Only lots with stock are shown."
        value={q}
        onChange={(e) => setQ(e.target.value)}
        error={error}
        autoComplete="off"
      />
      <div aria-live="polite" aria-busy={lots.isFetching}>
        {lots.isPending ? (
          <Loading label="Loading lots…" />
        ) : lots.isError ? (
          <Alert tone="error">{lots.error.message}</Alert>
        ) : items.length === 0 ? (
          <p className="text-stone-700">{debounced ? `No open lot matches “${debounced}”.` : "No open lots with stock."}</p>
        ) : (
          <ul className="flex flex-col gap-2" aria-label="Open lots">
            {items.map((l) => (
              <li key={l.id}>
                <button
                  type="button"
                  onClick={() => onChange(l)}
                  className="flex min-h-14 w-full items-center justify-between gap-3 rounded-xl border-2 border-stone-300 bg-white px-3 py-2 text-left hover:border-brand-800"
                  data-testid="lot-option"
                >
                  <LotSummary lot={l} />
                  <span className="shrink-0 font-semibold text-brand-900">Choose</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

export function LotSummary({ lot }: { lot: Pick<Lot, "short_ref" | "crop" | "available_quantity" | "unit" | "farmer"> }) {
  return (
    <span className="flex min-w-0 flex-col">
      <span className="flex flex-wrap items-center gap-2 font-bold">
        {lot.crop} <RefBadge>{lot.short_ref}</RefBadge>
      </span>
      <span className="text-sm text-stone-700">
        {lot.farmer.display_name} ({lot.farmer.short_ref})
      </span>
      <span className="tabular text-sm font-semibold">{formatQuantity(lot.available_quantity, lot.unit)} available</span>
    </span>
  );
}
