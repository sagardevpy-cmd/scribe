import { MODE_LABELS, type PaymentMode } from "../../api/money";
import { Amount, Button, Card } from "../../components/ui";
import { formatDate } from "../../lib/format";
import { formatPaise } from "../../lib/money";
import { str } from "../../lib/payload";
import type { ExtensionProps } from "../sales/SaleDraftCard";
import { BeforeAfter, LotLine, PaiseRows, PartyBlock, SafeAmount } from "../sales/previewKit";
import { arr, paise, pv } from "../sales/previewData";

function ModeLine({ mode }: { mode: string | null }) {
  return (
    <p className="mt-2">
      <span className="text-stone-600">Paid by: </span>
      <span className="font-semibold">{mode === "party_credit" ? "Buyer's existing credit (no new money)" : mode ? (MODE_LABELS[mode as PaymentMode] ?? mode) : "—"}</span>
    </p>
  );
}

export function CollectionDraftCard(props: ExtensionProps) {
  const { draft, busy, disabled, onPatch } = props;
  const p = draft.preview;
  const allocations = arr(p["allocations"]);
  const debts = arr(p["open_debts"]).length ? arr(p["open_debts"]) : allocations;
  const open = draft.status === "awaiting_confirmation" || draft.status === "blocked";
  const explicit = str(p["allocation_mode"]) === "explicit" || Array.isArray(draft.payload["allocations"]);
  const editing = false;

  return (
    <>
      <Card labelledBy="collection-title">
        <h2 id="collection-title" className="text-lg font-bold">
          Money received from buyer
        </h2>
        {(p.missing_fields ?? []).includes("allocations") ? (
          <p className="mt-2 rounded-lg bg-amber-100 px-3 py-2 font-semibold text-amber-950" data-testid="collection-blocked">
            The chosen allocation no longer fits the open dues. Change the allocation or use oldest first; nothing can be saved until then.
          </p>
        ) : null}
        {(p.missing_fields ?? []).includes("amount_paise") ? (
          <p className="mt-2 rounded-lg bg-amber-100 px-3 py-2 font-semibold text-amber-950" data-testid="collection-blocked">
            This amount is more than can be applied (the buyer&apos;s credit or open dues). Change the amount below; nothing can be saved until then.
          </p>
        ) : null}
        <PartyBlock label="Buyer" party={p["party"] ?? p["buyer"]} />
        <p className="mt-3" data-testid="collection-amount">
          <Amount paise={paise(pv(draft, "amount_paise"))} size="xl" />
        </p>
        <ModeLine mode={str(pv(draft, "mode"))} />
        <h3 className="mt-4 font-bold">Applied to {explicit ? "(your choice)" : "(oldest first)"}</h3>
        {allocations.length === 0 ? (
          <p className="text-stone-700">Not applied to any due.</p>
        ) : (
          <ul className="divide-y divide-stone-200" data-testid="allocations">
            {allocations.map((a, i) => (
              <li key={str(a["debt_id"]) ?? i} className="flex flex-wrap items-baseline justify-between gap-2 py-2" data-testid="allocation-row">
                <span className="min-w-0">
                  <span className="font-semibold">{str(a["label"]) ?? "Due"}</span>
                  <span className="block text-sm text-stone-600">
                    {[str(a["effective_date"]) ? formatDate(str(a["effective_date"])) : null, paise(a["outstanding_paise"]) ? `due ${formatPaise(paise(a["outstanding_paise"]))}` : null, paise(a["outstanding_after_paise"]) ? `after ${formatPaise(paise(a["outstanding_after_paise"]))}` : null]
                      .filter(Boolean)
                      .join(" · ")}
                  </span>
                </span>
                <Amount paise={paise(a["amount_paise"])} />
              </li>
            ))}
          </ul>
        )}
        {paise(p["unapplied_paise"]) && paise(p["unapplied_paise"]) !== "0" ? (
          <div className="mt-2 rounded-lg bg-amber-50 px-3 py-2" data-testid="collection-unapplied">
            <p className="font-semibold">Extra kept as credit for this buyer: {formatPaise(paise(p["unapplied_paise"]))}</p>
            <p className="text-sm text-stone-700">Not income and not refunded. It can be applied to a later due.</p>
          </div>
        ) : null}
        {paise(p["buyer_due_before_paise"]) || paise(p["buyer_due_after_paise"]) ? (
          <div className="mt-3">
            <BeforeAfter
              label="Buyer due"
              testId="collection-buyer-due"
              before={<SafeAmount k="buyer_due_before_paise" value={paise(p["buyer_due_before_paise"])} />}
              after={<SafeAmount k="buyer_due_after_paise" value={paise(p["buyer_due_after_paise"])} />}
            />
          </div>
        ) : null}
        {paise(p["party_credit_before_paise"]) && str(pv(draft, "mode")) === "party_credit" ? (
          <div className="mt-3">
            <BeforeAfter
              label="Buyer credit"
              testId="collection-credit"
              before={<SafeAmount k="party_credit_before_paise" value={paise(p["party_credit_before_paise"])} />}
              after={<SafeAmount k="party_credit_after_paise" value={paise(p["party_credit_after_paise"])} />}
            />
          </div>
        ) : null}
        {open && debts.length > 0 && !editing ? (
          <div className="mt-3 flex flex-col gap-2 sm:flex-row">
            {explicit ? (
              <Button variant="ghost" onClick={() => onPatch({ allocations: null })} disabled={disabled || busy}>
                Use oldest first
              </Button>
            ) : null}
          </div>
        ) : null}
      </Card>
    </>
  );
}

export function PayoutDraftCard(props: ExtensionProps) {
  const { draft } = props;
  const p = draft.preview;
  const open = draft.status === "awaiting_confirmation" || draft.status === "blocked";
  const isAdvance = draft.kind === "advance";
  return (
    <>
      <Card labelledBy="payout-title">
        <h2 id="payout-title" className="text-lg font-bold">
          {isAdvance ? "New cash advance to farmer" : "Payment to farmer"}
        </h2>
        <PartyBlock label="Farmer" party={p["farmer"] ?? p["party"]} />
        <LotLine lot={p["lot"]} />
        <p className="mt-3">
          <Amount paise={paise(pv(draft, "amount_paise"))} size="xl" />
        </p>
        <ModeLine mode={str(pv(draft, "mode"))} />
        <div className="mt-3 grid gap-2 sm:grid-cols-2">
          {paise(p["payable_before_paise"]) || paise(p["payable_after_paise"]) ? (
            <BeforeAfter label="Owed to farmer" testId="payout-payable" before={<SafeAmount k="payable_before_paise" value={paise(p["payable_before_paise"])} />} after={<SafeAmount k="payable_after_paise" value={paise(p["payable_after_paise"])} />} />
          ) : null}
          {paise(p["advance_before_paise"]) || paise(p["advance_after_paise"]) ? (
            <BeforeAfter label="Advance outstanding" testId="payout-advance" before={<SafeAmount k="advance_before_paise" value={paise(p["advance_before_paise"])} />} after={<SafeAmount k="advance_after_paise" value={paise(p["advance_after_paise"])} />} />
          ) : null}
        </div>
        <PaiseRows
          source={p}
          rows={[
            { key: "from_payable_paise", label: "Paid from what is owed" },
            { key: "new_advance_paise", label: "Extra recorded as a new advance" },
          ]}
        />
        {open && (draft.preview.missing_fields ?? []).includes("excess_as_advance") ? (
          <div className="mt-3 rounded-xl border-2 border-amber-500 bg-amber-50 p-3">
            <p className="font-semibold">This is more than what is owed to the farmer.</p>
            <p className="text-sm text-stone-800">Record the extra as a new advance, or reduce the amount below.</p>
            <Button variant="secondary" className="mt-2" onClick={() => props.onPatch({ excess_as_advance: true })} loading={props.busy} loadingText="Updating…" disabled={props.disabled}>
              Record the extra as a new advance
            </Button>
          </div>
        ) : null}
      </Card>
    </>
  );
}

export function CostPaymentDraftCard(props: ExtensionProps) {
  const { draft } = props;
  const p = draft.preview;
  const category = str(pv(draft, "category"));
  return (
    <>
      <Card labelledBy="cost-title">
        <h2 id="cost-title" className="text-lg font-bold">
          Paying {category === "transport" ? "transport" : "labour (hamali)"}
        </h2>
        {str(pv(draft, "note")) ? <p className="mt-2">Note: {str(pv(draft, "note"))}</p> : null}
        <p className="mt-3">
          <Amount paise={paise(pv(draft, "amount_paise"))} size="xl" />
        </p>
        <ModeLine mode={str(pv(draft, "mode"))} />
        {paise(p["owed_before_paise"]) || paise(p["owed_after_paise"]) ? (
          <div className="mt-3">
            <BeforeAfter label="Still to pay" before={<SafeAmount k="owed_before_paise" value={paise(p["owed_before_paise"])} />} after={<SafeAmount k="owed_after_paise" value={paise(p["owed_after_paise"])} />} />
          </div>
        ) : null}
      </Card>
    </>
  );
}
