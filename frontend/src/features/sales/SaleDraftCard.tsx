import { MODE_LABELS, type PaymentMode } from "../../api/money";
import type { Draft, Party } from "../../api/types";
import { PartyIdentity } from "../../components/draft/PreviewParts";
import { Button, Card } from "../../components/ui";
import { formatQuantity } from "../../lib/decimal";
import { formatPaise } from "../../lib/money";
import { str } from "../../lib/payload";
import { BeforeAfter, FeeList, LotLine, PaiseRows, PartyBlock, SafeAmount } from "./previewKit";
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
              before={<SafeAmount k="buyer_due_before_paise" value={paise(p["buyer_due_before_paise"])} />}
              after={<SafeAmount k="buyer_due_after_paise" value={paise(p["buyer_due_after_paise"])} />}
            />
          ) : null}
          {paise(p["farmer_payable_before_paise"]) || paise(p["farmer_payable_after_paise"]) ? (
            <BeforeAfter
              label="Owed to farmer"
              testId="sale-farmer-payable"
              before={<SafeAmount k="farmer_payable_before_paise" value={paise(p["farmer_payable_before_paise"])} />}
              after={<SafeAmount k="farmer_payable_after_paise" value={paise(p["farmer_payable_after_paise"])} />}
            />
          ) : null}
        </div>
      </Card>

    </>
  );
}
