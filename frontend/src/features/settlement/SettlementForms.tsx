import { useState, type FormEvent } from "react";
import { useParams, useSearchParams } from "react-router";
import { isApiError } from "../../api/client";
import { moneyApi, type CreateReturnRequest, type CreateSettlementRequest } from "../../api/money";
import type { Lot, Party } from "../../api/types";
import { Alert, Button, ErrorSummary, Loading, PageTitle, TextField } from "../../components/ui";
import { compareDecimal, formatQuantity, isUnit, UNIT_LABELS, validateQuantity } from "../../lib/decimal";
import { todayInKolkata } from "../../lib/format";
import { useLot, useParty } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";
import { MergedPartyNotice } from "../sales/MergedPartyNotice";
import { LotSummary, PartyPicker } from "../sales/pickers";
import { errorList, useDraftForm, type FieldErrors } from "../sales/useDraftForm";

function useLotPage() {
  const { lotId = "" } = useParams();
  const ws = useWorkspace();
  return useLot(ws.workspaceId, lotId);
}

function LotGate({ title, children }: { title: string; children: (lot: Lot) => React.ReactNode }) {
  const lot = useLotPage();
  if (lot.isPending) return <Loading label="Loading lot…" />;
  if (lot.isError)
    return (
      <>
        <PageTitle>{title}</PageTitle>
        <Alert tone="error">{isApiError(lot.error, "not_found") ? "This lot does not exist in this business." : lot.error.message}</Alert>
      </>
    );
  return <>{children(lot.data)}</>;
}

export function SettlementNew() {
  return <LotGate title="Settle lot">{(lot) => <SettlementForm lot={lot} />}</LotGate>;
}

function SettlementForm({ lot }: { lot: Lot }) {
  const form = useDraftForm<CreateSettlementRequest>(moneyApi.createSettlementDraft);

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    form.submit({}, { subject: "lot", lot_id: lot.id });
  }

  return (
    <>
      <PageTitle sub="See gross, fees, labour, advance recovery and net payable before finalising.">Settle lot</PageTitle>
      <div className="mb-4 rounded-xl border border-stone-300 bg-white p-3">
        <LotSummary lot={lot} />
      </div>
      {compareDecimal(lot.available_quantity, "0") > 0 ? (
        <div className="mb-4">
          <Alert tone="warning" live={false} title="This lot still has stock">
            {formatQuantity(lot.available_quantity, lot.unit)} not yet sold. The settlement covers sales so far and the lot stays open.
          </Alert>
        </div>
      ) : null}
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4">
        {form.formError ? (
          <Alert tone="error" title="Could not make the preview" focusRef={form.summaryRef}>
            {form.formError}
          </Alert>
        ) : null}
        <ErrorSummary errors={errorList(form.errors, {})} focusRef={form.summaryRef} />
        <MergedPartyNotice error={form.lastError} />
        <p className="text-stone-700">On the preview you choose which outstanding advances to recover. Recovery is capped at the money available.</p>
        <Button type="submit" block className="min-h-14 text-lg" loading={form.pending} loadingText="Making preview…">
          Preview settlement
        </Button>
      </form>
    </>
  );
}

export function LotReturnNew() {
  return <LotGate title="Return stock">{(lot) => <ReturnForm lot={lot} />}</LotGate>;
}

function ReturnForm({ lot }: { lot: Lot }) {
  const [quantity, setQuantity] = useState("");
  const [reason, setReason] = useState("");
  const form = useDraftForm<CreateReturnRequest>((ws, body) => moneyApi.createReturnDraft(ws, lot.id, body));
  const ids = { quantity: "return-quantity", reason: "return-reason" };
  const unit = isUnit(lot.unit) ? lot.unit : null;

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    const errs: FieldErrors = {};
    let qty: string | null = null;
    if (unit) {
      const q = validateQuantity(quantity, unit);
      if (!q.ok) errs["quantity"] = q.error;
      else if (compareDecimal(q.value, lot.available_quantity) > 0) errs["quantity"] = `Only ${formatQuantity(lot.available_quantity, lot.unit)} available.`;
      else qty = q.value;
    } else errs["quantity"] = "This lot's unit is not supported here.";
    if (!reason.trim()) errs["reason"] = "Say why the stock is going back.";
    form.submit(errs, qty && reason.trim() ? { quantity: qty, reason: reason.trim() } : null);
  }

  return (
    <>
      <PageTitle sub="Stock given back to the farmer. This is not a sale and records no money.">Return stock</PageTitle>
      <div className="mb-4 rounded-xl border border-stone-300 bg-white p-3">
        <LotSummary lot={lot} />
      </div>
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-5">
        <ErrorSummary errors={errorList(form.errors, ids)} focusRef={form.summaryRef} />
        <MergedPartyNotice error={form.lastError} />
        {form.formError ? (
          <Alert tone="error" title="Could not make the preview" focusRef={form.summaryRef}>
            {form.formError}
          </Alert>
        ) : null}
        <TextField
          id={ids.quantity}
          label={unit ? `Quantity (${UNIT_LABELS[unit].many})` : "Quantity"}
          inputMode="decimal"
          value={quantity}
          onChange={(e) => setQuantity(e.target.value)}
          error={form.errors["quantity"]}
        />
        <TextField id={ids.reason} label="Reason" value={reason} onChange={(e) => setReason(e.target.value)} error={form.errors["reason"]} />
        <Button type="submit" block className="min-h-14 text-lg" loading={form.pending} loadingText="Making preview…">
          Preview return
        </Button>
      </form>
    </>
  );
}

export function FarmerDaySettlementNew() {
  const ws = useWorkspace();
  const [params] = useSearchParams();
  const farmerId = params.get("farmer");
  const prefill = useParty(ws.workspaceId, farmerId);
  if (farmerId && prefill.isPending) return <Loading label="Loading farmer…" />;
  return <FarmerDayForm initialFarmer={prefill.data?.roles.includes("farmer") ? prefill.data : null} />;
}

function FarmerDayForm({ initialFarmer }: { initialFarmer: Party | null }) {
  const ws = useWorkspace();
  const [farmer, setFarmer] = useState<Party | null>(initialFarmer);
  const [date, setDate] = useState(todayInKolkata());
  const form = useDraftForm<CreateSettlementRequest>(moneyApi.createSettlementDraft, { farmer_id: "farmer", business_date: "date" });
  const ids = { farmer: "settle-farmer", date: "settle-date" };

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    const errs: FieldErrors = {};
    if (!farmer) errs["farmer"] = "Choose the farmer.";
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) errs["date"] = "Choose the date.";
    form.submit(errs, farmer ? { subject: "farmer_day", farmer_id: farmer.id, business_date: date } : null);
  }

  return (
    <>
      <PageTitle sub="Settles all of this farmer's unsettled sales on one day. You choose advance recovery on the preview.">Settle farmer for a day</PageTitle>
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-5">
        <ErrorSummary errors={errorList(form.errors, ids)} focusRef={form.summaryRef} />
        <MergedPartyNotice error={form.lastError} />
        {form.formError ? (
          <Alert tone="error" title="Could not make the preview" focusRef={form.summaryRef}>
            {form.formError}
          </Alert>
        ) : null}
        <PartyPicker id={ids.farmer} label="Farmer" role="farmer" workspaceId={ws.workspaceId} value={farmer} onChange={setFarmer} error={form.errors["farmer"]} />
        <TextField id={ids.date} type="date" label="Business day" max={todayInKolkata()} value={date} onChange={(e) => setDate(e.target.value)} error={form.errors["date"]} />
        <Button type="submit" block className="min-h-14 text-lg" loading={form.pending} loadingText="Making preview…">
          Preview settlement
        </Button>
      </form>
    </>
  );
}
