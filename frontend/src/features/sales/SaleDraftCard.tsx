import { useState, type FormEvent } from "react";
import { MODE_LABELS, type PaymentMode } from "../../api/money";
import type { Draft, Party } from "../../api/types";
import { PartyIdentity } from "../../components/draft/PreviewParts";
import { Amount, Button, Card, ChoiceGroup, TextField } from "../../components/ui";
import { formatQuantity, isUnit, validateQuantity, validateRate } from "../../lib/decimal";
import { fieldLabel } from "../../lib/format";
import { formatPaise, paiseToRupeeInput, rupeesToPaise } from "../../lib/money";
import { str } from "../../lib/payload";
import { useWorkspace } from "../../state/workspace";
import { PartyPicker } from "./pickers";
import { BeforeAfter, FeeList, LotLine, PaiseRows, PartyBlock } from "./previewKit";
import { arr, obj, paise, pv } from "./previewData";

export interface ExtensionProps {
  draft: Draft;
  busy: boolean;
  disabled: boolean;
  onPatch: (changes: Record<string, unknown>) => void;
}

function saleFees(draft: Draft) {
  const fees = arr(draft.preview["fees"]);
  if (fees.length) return fees;
  const out: Record<string, unknown>[] = [];
  const p = draft.preview;
  const ff = paise(p["farmer_fee_paise"]) ?? paise(p["farmer_commission_paise"]);
  const bf = paise(p["buyer_fee_paise"]) ?? paise(p["buyer_commission_paise"]);
  if (ff && ff !== "0") out.push({ label: "Farmer commission", payer: "farmer", amount_paise: ff });
  if (bf && bf !== "0") out.push({ label: "Buyer commission", payer: "buyer", amount_paise: bf });
  for (const c of arr(p["handling_charges"])) out.push({ label: str(c["category"]) === "transport" ? "Transport" : "Labour", payer: c["payer"], amount_paise: c["amount_paise"] });
  return out;
}

export function SaleDraftCard({ draft, busy, disabled, onPatch }: ExtensionProps) {
  const p = draft.preview;
  const unit = str(pv(draft, "unit")) ?? str(obj(p["lot"])?.["unit"]);
  const priceUnit = str(pv(draft, "price_unit")) ?? unit;
  const quantity = str(pv(draft, "quantity"));
  const rate = str(pv(draft, "rate_rupees"));
  const mode = str(pv(draft, "payment_mode"));
  const gross = paise(p["gross_paise"]);
  const conversion = obj(p["conversion"]);
  const open = draft.status === "awaiting_confirmation" || draft.status === "blocked";
  const buyerCandidates = arr(obj(p["candidates"])?.["buyers"] ?? p["buyer_candidates"]);
  const lotCandidates = arr(obj(p["candidates"])?.["lots"] ?? p["lot_candidates"]);

  return (
    <>
      {open && (buyerCandidates.length > 0 || lotCandidates.length > 0) ? (
        <Card className="border-2 border-amber-500" labelledBy="sale-choose-title">
          <h2 id="sale-choose-title" className="text-xl font-bold">
            Which one did you mean?
          </h2>
          <p className="text-stone-700">More than one record matches. Check the village, crop and reference.</p>
          {lotCandidates.length ? (
            <ul className="mt-3 flex flex-col gap-2" aria-label="Matching lots">
              {lotCandidates.map((l) => (
                <li key={str(l["id"]) ?? ""} className="flex flex-col gap-2 rounded-xl border border-stone-300 p-3 sm:flex-row sm:items-center sm:justify-between" data-testid="lot-candidate">
                  <LotLine lot={l} />
                  <Button variant="secondary" disabled={busy || disabled} onClick={() => onPatch({ lot_id: l["id"] })}>
                    Use this lot
                  </Button>
                </li>
              ))}
            </ul>
          ) : null}
          {buyerCandidates.length ? (
            <ul className="mt-3 flex flex-col gap-2" aria-label="Matching buyers">
              {buyerCandidates.map((b) => (
                <li key={str(b["id"]) ?? ""} className="flex flex-col gap-2 rounded-xl border border-stone-300 p-3 sm:flex-row sm:items-center sm:justify-between" data-testid="buyer-candidate">
                  <PartyIdentity party={b as Partial<Party>} compact />
                  <Button variant="secondary" disabled={busy || disabled} onClick={() => onPatch({ buyer_id: b["id"] })}>
                    Use this buyer
                  </Button>
                </li>
              ))}
            </ul>
          ) : null}
        </Card>
      ) : null}

      <Card labelledBy="sale-preview-title">
        <h2 id="sale-preview-title" className="text-lg font-bold">
          Sale
        </h2>
        {str(p["deal_mode"]) === "fee_only" ? (
          <p className="mt-2 rounded-lg bg-sky-50 px-3 py-2 text-sky-950">Fee-only deal: the produce value is paid directly by the buyer to the farmer. Only fees are recorded.</p>
        ) : null}
        <LotLine lot={p["lot"]} unit={unit} />
        <PartyBlock label="Farmer" party={p["farmer"]} />
        <PartyBlock label="Buyer" party={p["buyer"]} />
        <div className="mt-3 rounded-xl bg-brand-50 p-3" data-testid="sale-math">
          {conversion ? (
            <p className="tabular text-lg" data-testid="sale-conversion-math">
              {formatQuantity(quantity, unit)} × {str(conversion["factor"])} {str(conversion["to_unit"])} × {rate ? `₹${rate}` : "rate missing"}
              <span className="block text-sm text-stone-700">
                = {formatQuantity(str(p["priced_quantity"]), str(conversion["to_unit"]))} priced, using recorded conversion version {typeof conversion["version"] === "number" ? conversion["version"] : ""}
                {str(conversion["provenance"]) ? ` (${str(conversion["provenance"])})` : ""}
              </span>
            </p>
          ) : (
            <p className="tabular text-lg">
              {formatQuantity(quantity, unit)} × {rate ? `₹${rate}` : "rate missing"}
              {priceUnit ? ` per ${priceUnit}` : ""}
            </p>
          )}
          <p className="tabular text-2xl font-bold" data-testid="sale-gross">
            = {gross ? formatPaise(gross) : "—"}
          </p>
        </div>
        <h3 className="mt-3 font-bold">Fees and charges</h3>
        {saleFees(draft).length ? <FeeList fees={saleFees(draft)} /> : <p className="text-stone-700">No fees on this sale.</p>}
        <PaiseRows
          source={p}
          testPrefix="sale"
          rows={[
            { key: "buyer_total_paise", label: "Buyer pays in total", emphasis: true },
            { key: "amount_received_paise", label: "Received now" },
          ]}
        />
        <p className="mt-2">
          <span className="text-stone-600">Payment: </span>
          <span className="font-semibold" data-testid="sale-mode">
            {mode ? (MODE_LABELS[mode as PaymentMode] ?? mode) : "Not given"}
          </span>
        </p>
        <div className="mt-3 grid gap-2 sm:grid-cols-2">
          {p["stock_before"] !== undefined || p["stock_after"] !== undefined ? (
            <BeforeAfter
              label="Lot stock"
              testId="sale-stock"
              before={formatQuantity(str(p["stock_before"]) ?? "—", unit)}
              after={formatQuantity(str(p["stock_after"]) ?? "—", unit)}
            />
          ) : null}
          {paise(p["buyer_due_before_paise"]) || paise(p["buyer_due_after_paise"]) ? (
            <BeforeAfter
              label="Buyer due"
              testId="sale-buyer-due"
              before={<Amount paise={paise(p["buyer_due_before_paise"])} />}
              after={<Amount paise={paise(p["buyer_due_after_paise"])} />}
            />
          ) : null}
          {paise(p["farmer_payable_before_paise"]) || paise(p["farmer_payable_after_paise"]) ? (
            <BeforeAfter
              label="Owed to farmer"
              testId="sale-farmer-payable"
              before={<Amount paise={paise(p["farmer_payable_before_paise"])} />}
              after={<Amount paise={paise(p["farmer_payable_after_paise"])} />}
            />
          ) : null}
        </div>
      </Card>

      {open ? <SaleEditor draft={draft} busy={busy} disabled={disabled} onPatch={onPatch} /> : null}
    </>
  );
}

const SALE_FIELDS = ["quantity", "rate_rupees", "payment_mode", "amount_received_paise", "buyer_id", "lot_id"];

function SaleEditor({ draft, busy, disabled, onPatch }: ExtensionProps) {
  const ws = useWorkspace();
  const missing = (draft.preview.missing_fields ?? []).filter((f) => SALE_FIELDS.includes(f));
  const [openEditor, setOpenEditor] = useState(missing.length > 0);
  const unit = str(pv(draft, "unit")) ?? str(obj(draft.preview["lot"])?.["unit"]);
  const initial = {
    quantity: str(draft.payload["quantity"]) ?? "",
    rate: str(draft.payload["rate_rupees"]) ?? "",
    mode: (str(draft.payload["payment_mode"]) ?? "") as PaymentMode | "",
    received: paise(draft.payload["amount_received_paise"]) ? paiseToRupeeInput(paise(draft.payload["amount_received_paise"])!) : "",
  };
  const [quantity, setQuantity] = useState(initial.quantity);
  const [rate, setRate] = useState(initial.rate);
  const [mode, setMode] = useState<PaymentMode | "">(initial.mode);
  const [received, setReceived] = useState(initial.received);
  const [buyer, setBuyer] = useState<Party | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const needsBuyer = missing.includes("buyer_id");

  function submit(e: FormEvent) {
    e.preventDefault();
    const changes: Record<string, unknown> = {};
    const errs: Record<string, string> = {};
    if (quantity !== initial.quantity || missing.includes("quantity")) {
      const q = unit && isUnit(unit) ? validateQuantity(quantity, unit) : quantity.trim() ? { ok: true as const, value: quantity.trim() } : { ok: false as const, error: "Enter the quantity." };
      if (!q.ok) errs["quantity"] = q.error;
      else changes["quantity"] = q.value;
    }
    if (rate !== initial.rate || missing.includes("rate_rupees")) {
      const r = validateRate(rate);
      if (!r.ok) errs["rate_rupees"] = r.error;
      else changes["rate_rupees"] = r.value;
    }
    if (mode !== initial.mode || missing.includes("payment_mode")) {
      if (!mode) errs["payment_mode"] = "Choose how the buyer pays.";
      else changes["payment_mode"] = mode;
    }
    if (mode && mode !== "credit" && received !== initial.received) {
      if (received.trim()) {
        const r = rupeesToPaise(received);
        if (!r.ok) errs["amount_received_paise"] = r.error;
        else changes["amount_received_paise"] = r.paise;
      } else changes["amount_received_paise"] = null;
    }
    if (buyer) changes["buyer_id"] = buyer.id;
    else if (needsBuyer) errs["buyer_id"] = "Choose the buyer.";
    setErrors(errs);
    if (Object.keys(errs).length) return;
    if (Object.keys(changes).length === 0) {
      setErrors({ form: "Nothing was changed." });
      return;
    }
    onPatch(changes);
  }

  return (
    <Card labelledBy="sale-edit-title" className={missing.length ? "border-2 border-amber-500" : ""}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="sale-edit-title" className="text-lg font-bold">
          {missing.length ? "A few details are missing" : "Change a detail"}
        </h2>
        {!missing.length ? (
          <Button variant="ghost" onClick={() => setOpenEditor((v) => !v)} aria-expanded={openEditor} aria-controls="sale-edit-form">
            {openEditor ? "Hide" : "Edit"}
          </Button>
        ) : null}
      </div>
      {missing.length ? (
        <ul className="mt-1 list-disc pl-5" data-testid="missing-fields">
          {missing.map((f) => (
            <li key={f}>{fieldLabel(f) === f.replace(/_/g, " ") ? f.replace(/_id$/, "").replace(/_/g, " ") : fieldLabel(f)}</li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-stone-700">Changing a detail makes a new version. The old preview can no longer be confirmed.</p>
      )}
      {openEditor ? (
        <form id="sale-edit-form" onSubmit={submit} noValidate className="mt-3 flex flex-col gap-3">
          <TextField id="edit-quantity" label="Quantity" inputMode="decimal" value={quantity} onChange={(e) => setQuantity(e.target.value)} error={errors["quantity"]} />
          <TextField id="edit-rate" label="Rate" prefix="₹" inputMode="decimal" value={rate} onChange={(e) => setRate(e.target.value)} error={errors["rate_rupees"]} />
          <ChoiceGroup<PaymentMode>
            id="edit-mode"
            legend="Payment"
            name="edit_payment_mode"
            value={mode}
            onChange={setMode}
            columns={2}
            error={errors["payment_mode"]}
            options={(["credit", "cash", "upi", "bank"] as const).map((m) => ({ value: m, label: MODE_LABELS[m] }))}
          />
          {mode && mode !== "credit" ? (
            <TextField
              id="edit-received"
              label="Amount received now"
              optional
              prefix="₹"
              inputMode="decimal"
              hint="Leave blank if paid in full."
              value={received}
              onChange={(e) => setReceived(e.target.value)}
              error={errors["amount_received_paise"]}
            />
          ) : null}
          <PartyPicker
            id="edit-buyer"
            label={needsBuyer ? "Buyer" : "Change buyer (optional)"}
            role="buyer"
            workspaceId={ws.workspaceId}
            value={buyer}
            onChange={setBuyer}
            error={errors["buyer_id"]}
          />
          {errors["form"] ? <p className="text-sm font-semibold text-red-800">{errors["form"]}</p> : null}
          <Button type="submit" variant="secondary" loading={busy} loadingText="Updating…" disabled={disabled}>
            Update preview
          </Button>
        </form>
      ) : null}
    </Card>
  );
}
