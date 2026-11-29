import { useState, type FormEvent } from "react";
import { Amount, Button, Card, TextField } from "../../components/ui";
import { formatQuantity, validateQuantity, isUnit } from "../../lib/decimal";
import { formatDate } from "../../lib/format";
import { formatPaise } from "../../lib/money";
import { str } from "../../lib/payload";
import type { ExtensionProps } from "../sales/SaleDraftCard";
import { BeforeAfter, LotLine, PaiseRows, PartyBlock } from "../sales/previewKit";
import { arr, obj, paise, pv } from "../sales/previewData";

export function SettlementDraftCard({ draft, busy, disabled, onPatch }: ExtensionProps) {
  const p = draft.preview;
  const open = draft.status === "awaiting_confirmation" || draft.status === "blocked";
  const advances = arr(p["outstanding_advances"]);
  const sales = arr(p["sales"]);
  const lots = Array.isArray(p["lots"]) ? (p["lots"] as unknown[]).filter((x): x is string => typeof x === "string") : [];
  const current = Array.isArray(draft.payload["advance_ids"]) ? (draft.payload["advance_ids"] as unknown[]).filter((x): x is string => typeof x === "string") : null;
  const [selected, setSelected] = useState<string[]>(current ?? advances.map((a) => str(a["advance_id"]) ?? "").filter(Boolean));
  const needsChoice = (p.missing_fields ?? []).includes("advance_ids");
  const toggle = (id: string) => setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));
  const submit = (e: FormEvent) => {
    e.preventDefault();
    onPatch({ advance_ids: selected });
  };

  return (
    <>
      <Card labelledBy="settlement-title">
        <h2 id="settlement-title" className="text-lg font-bold">
          Settle {str(p["subject"]) === "farmer_day" ? "farmer's day" : "lot"}
        </h2>
        {str(p["business_date"]) && str(p["subject"]) === "farmer_day" ? <p className="mt-1 font-semibold">Date: {formatDate(str(p["business_date"]))}</p> : null}
        {lots.length ? <p className="mt-1 text-stone-700">Lots: {lots.join(", ")}</p> : <LotLine lot={p["lot"]} />}
        <PartyBlock label="Farmer" party={p["farmer"]} />
        {p["lot_open"] === true || str(p["lot_status"]) === "open" ? (
          <p className="mt-2 rounded-lg bg-amber-100 px-3 py-2 font-semibold text-amber-950">This lot still has stock. It stays open.</p>
        ) : null}
        <PaiseRows
          source={p}
          testPrefix="settlement"
          rows={[
            { key: "gross_paise", label: "Total sales (gross)", emphasis: true },
            { key: "farmer_fee_paise", label: "Farmer commission" },
            { key: "labour_paise", label: "Labour (hamali)" },
            { key: "transport_paise", label: "Transport" },
            { key: "proceeds_before_recovery_paise", label: "Available before recovery" },
            { key: "recovery_cap_paise", label: "Most that can be recovered" },
            { key: "recovery_paise", label: "Advance recovered now" },
            { key: "advance_remaining_paise", label: "Advance carried forward" },
            { key: "net_paise", label: "Net payable from this settlement", emphasis: true },
          ]}
        />
        {paise(p["farmer_payable_before_paise"]) || paise(p["farmer_payable_after_paise"]) ? (
          <div className="mt-3">
            <BeforeAfter label="Owed to farmer" testId="settlement-payable" before={<Amount paise={paise(p["farmer_payable_before_paise"])} />} after={<Amount paise={paise(p["farmer_payable_after_paise"])} />} />
          </div>
        ) : null}
        {sales.length ? (
          <details className="mt-3">
            <summary className="flex min-h-11 cursor-pointer items-center font-semibold text-brand-900">Sales included ({sales.length})</summary>
            <ul className="divide-y divide-stone-200">
              {sales.map((s, i) => (
                <li key={str(s["sale_id"]) ?? i} className="flex flex-wrap justify-between gap-2 py-2 text-sm">
                  <span>
                    {str(s["buyer_name"])} ({str(s["buyer_ref"])}) · {formatQuantity(str(s["quantity"]), str(s["unit"]))} × ₹{str(s["rate_rupees"])}
                  </span>
                  <span className="tabular font-semibold">{formatPaise(paise(s["gross_paise"]))}</span>
                </li>
              ))}
            </ul>
          </details>
        ) : null}
      </Card>
      {open && advances.length > 0 ? (
        <Card labelledBy="recovery-title" className={needsChoice ? "border-2 border-amber-500" : ""}>
          <h2 id="recovery-title" className="text-lg font-bold">
            Which advances to recover?
          </h2>
          <p className="text-sm text-stone-700">Recovery is applied once and capped at the money available. Anything not covered carries forward.</p>
          <form onSubmit={submit} noValidate className="mt-2 flex flex-col gap-2">
            <fieldset className="flex flex-col gap-2">
              <legend className="sr-only">Outstanding advances</legend>
              {advances.map((a) => {
                const id = str(a["advance_id"]) ?? "";
                return (
                  <label key={id} className="flex min-h-12 cursor-pointer items-center gap-3 rounded-xl border-2 border-stone-300 bg-white px-3 py-2">
                    <input type="checkbox" className="size-5 accent-brand-800" checked={selected.includes(id)} onChange={() => toggle(id)} />
                    <span className="flex-1">
                      {str(a["source"]) === "opening" ? "Opening advance" : "Advance"} · {formatDate(str(a["effective_date"]))}
                    </span>
                    <span className="tabular font-semibold">{formatPaise(paise(a["outstanding_paise"]))}</span>
                  </label>
                );
              })}
            </fieldset>
            <Button type="submit" variant="secondary" loading={busy} loadingText="Updating…" disabled={disabled}>
              {selected.length ? "Update preview" : "Recover nothing now"}
            </Button>
          </form>
        </Card>
      ) : null}
    </>
  );
}

export function ReturnDraftCard({ draft, busy, disabled, onPatch }: ExtensionProps) {
  const p = draft.preview;
  const open = draft.status === "awaiting_confirmation" || draft.status === "blocked";
  const unit = str(pv(draft, "unit")) ?? str(obj(p["lot"])?.["unit"]);
  const [value, setValue] = useState(str(draft.payload["quantity"]) ?? "");
  const [error, setError] = useState<string | undefined>();
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const q = unit && isUnit(unit) ? validateQuantity(value, unit) : value.trim() ? { ok: true as const, value: value.trim() } : { ok: false as const, error: "Enter the quantity." };
    if (!q.ok) return setError(q.error);
    setError(undefined);
    onPatch({ quantity: q.value });
  };
  return (
    <>
      <Card labelledBy="return-title">
        <h2 id="return-title" className="text-lg font-bold">
          Stock returned to farmer
        </h2>
        <LotLine lot={p["lot"]} unit={unit} />
        <p className="mt-2 tabular text-2xl font-bold">{formatQuantity(str(pv(draft, "quantity")), unit)}</p>
        {str(pv(draft, "reason")) ? <p className="text-stone-700">Reason: {str(pv(draft, "reason"))}</p> : null}
        <div className="mt-3">
          <BeforeAfter label="Lot stock" testId="return-stock" before={formatQuantity(str(p["stock_before"]) ?? "—", unit)} after={formatQuantity(str(p["stock_after"]) ?? "—", unit)} />
        </div>
        <p className="mt-2 text-sm text-stone-700">A return is not a sale: no money is recorded.</p>
      </Card>
      {open ? (
        <Card labelledBy="return-edit-title">
          <h2 id="return-edit-title" className="text-lg font-bold">
            Change the quantity
          </h2>
          <form onSubmit={submit} noValidate className="mt-2 flex flex-col gap-3">
            <TextField id="edit-return-qty" label="Quantity returned" inputMode="decimal" value={value} onChange={(e) => setValue(e.target.value)} error={error} />
            <Button type="submit" variant="secondary" loading={busy} loadingText="Updating…" disabled={disabled}>
              Update preview
            </Button>
          </form>
        </Card>
      ) : null}
    </>
  );
}
