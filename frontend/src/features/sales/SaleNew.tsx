import { useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { moneyApi, MODE_LABELS, type CreateSaleRequest, type PaymentMode } from "../../api/money";
import type { Lot, Party } from "../../api/types";
import { Alert, Button, ChoiceGroup, ErrorSummary, Loading, PageTitle, SelectField, TextField } from "../../components/ui";
import { compareDecimal, formatQuantity, isUnit, UNIT_LABELS, UNITS, validateQuantity, validateRate, type Unit } from "../../lib/decimal";
import { rupeesToPaise } from "../../lib/money";
import { useLot } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";
import { MergedPartyNotice } from "./MergedPartyNotice";
import { latestConversions, useUnitConversions } from "./conversions";
import { LotPicker, PartyPicker } from "./pickers";
import { errorList, useDraftForm, type FieldErrors } from "./useDraftForm";

const IDS: Record<string, string> = {
  lot_id: "sale-lot",
  buyer_id: "sale-buyer",
  quantity: "sale-quantity",
  rate_rupees: "sale-rate",
  price_unit: "sale-price-unit",
  payment_mode: "sale-mode",
  amount_received_paise: "sale-received",
};

export function SaleNew() {
  const ws = useWorkspace();
  const [params] = useSearchParams();
  const lotId = params.get("lot");
  const lot = useLot(ws.workspaceId, lotId ?? "");
  if (lotId && lot.isPending) return <Loading label="Loading lot…" />;
  return <SaleForm initialLot={lotId && lot.data ? lot.data : null} />;
}

function SaleForm({ initialLot }: { initialLot: Lot | null }) {
  const ws = useWorkspace();
  const [lot, setLot] = useState<Lot | null>(initialLot);
  const [buyer, setBuyer] = useState<Party | null>(null);
  const [quantity, setQuantity] = useState("");
  const [rate, setRate] = useState("");
  const [priceUnit, setPriceUnit] = useState<string>(initialLot?.unit ?? "");
  const [mode, setMode] = useState<PaymentMode | "">("");
  const [received, setReceived] = useState("");
  const form = useDraftForm<CreateSaleRequest>(moneyApi.createSaleDraft);

  const unit: Unit | null = lot && isUnit(lot.unit) ? lot.unit : null;
  const conversions = useUnitConversions();
  const fromLot = lot ? latestConversions(conversions.data?.items ?? []).filter((c) => c.from_unit === lot.unit) : [];
  const priceUnitOptions = lot
    ? [
        { value: lot.unit, label: isUnit(lot.unit) ? UNIT_LABELS[lot.unit].one : lot.unit },
        ...fromLot.map((c) => ({ value: c.to_unit, label: `${c.to_unit} (1 ${lot.unit} = ${c.factor} ${c.to_unit}, v${c.version})` })),
      ]
    : UNITS.map((u) => ({ value: u, label: UNIT_LABELS[u].one }));
  const chosenConversion = lot && priceUnit && priceUnit !== lot.unit ? fromLot.find((c) => c.to_unit === priceUnit) : undefined;

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    const errs: FieldErrors = {};
    if (!lot) errs["lot_id"] = "Choose the lot being sold.";
    if (!buyer) errs["buyer_id"] = "Choose the buyer.";
    let qty: string | null = null;
    if (unit) {
      const q = validateQuantity(quantity, unit);
      if (!q.ok) errs["quantity"] = q.error;
      else if (lot && compareDecimal(q.value, lot.available_quantity) > 0)
        errs["quantity"] = `Only ${formatQuantity(lot.available_quantity, lot.unit)} available in this lot.`;
      else qty = q.value;
    } else if (lot) errs["quantity"] = "This lot's unit is not supported for sale here.";
    const r = validateRate(rate);
    if (!r.ok) errs["rate_rupees"] = r.error;
    const pu = priceUnit || lot?.unit || "";
    if (!pu) errs["price_unit"] = "Choose what the rate is for.";
    else if (lot && pu !== lot.unit && !fromLot.some((c) => c.to_unit === pu))
      errs["price_unit"] = `No ${lot.unit} to ${pu} conversion is recorded. The owner can add one in Settings.`;
    if (!mode) errs["payment_mode"] = "Choose cash, UPI, bank or credit.";
    let receivedPaise: string | undefined;
    if (mode && mode !== "credit" && received.trim()) {
      const p = rupeesToPaise(received);
      if (!p.ok) errs["amount_received_paise"] = p.error;
      else receivedPaise = p.paise;
    }
    const body: CreateSaleRequest | null =
      lot && buyer && qty && r.ok && mode && pu
        ? {
            lot_id: lot.id,
            buyer_id: buyer.id,
            quantity: qty,
            rate_rupees: r.value,
            price_unit: pu,
            payment_mode: mode,
            ...(receivedPaise ? { amount_received_paise: receivedPaise } : {}),
          }
        : null;
    form.submit(errs, body);
  }

  return (
    <>
      <PageTitle sub="You will see a preview with totals before anything is saved.">New sale</PageTitle>
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-5">
        <ErrorSummary errors={errorList(form.errors, IDS)} focusRef={form.summaryRef} />
        <MergedPartyNotice error={form.lastError} />
        {form.formError ? (
          <Alert tone="error" title="Could not make the preview" focusRef={form.summaryRef}>
            {form.formError}
          </Alert>
        ) : null}
        <LotPicker
          id={IDS["lot_id"]!}
          workspaceId={ws.workspaceId}
          value={lot}
          onChange={(l) => {
            setLot(l);
            if (l) setPriceUnit(l.unit);
          }}
          error={form.errors["lot_id"]}
        />
        <PartyPicker
          id={IDS["buyer_id"]!}
          label="Buyer"
          role="buyer"
          workspaceId={ws.workspaceId}
          value={buyer}
          onChange={setBuyer}
          error={form.errors["buyer_id"]}
          newPartyPath={ws.path("parties/new?role=buyer")}
        />
        <TextField
          id={IDS["quantity"]}
          label={unit ? `Quantity (${UNIT_LABELS[unit].many})` : "Quantity"}
          inputMode="decimal"
          value={quantity}
          onChange={(e) => setQuantity(e.target.value)}
          error={form.errors["quantity"]}
          hint={lot ? `${formatQuantity(lot.available_quantity, lot.unit)} available` : undefined}
        />
        <TextField
          id={IDS["rate_rupees"]}
          label="Rate"
          prefix="₹"
          inputMode="decimal"
          value={rate}
          onChange={(e) => setRate(e.target.value)}
          error={form.errors["rate_rupees"]}
        />
        <SelectField
          id={IDS["price_unit"]}
          label="Rate is per"
          value={priceUnit}
          onChange={(e) => setPriceUnit(e.target.value)}
          options={priceUnitOptions}
          placeholder="Choose"
          error={form.errors["price_unit"]}
          hint={
            chosenConversion
              ? `Uses the recorded conversion: 1 ${chosenConversion.from_unit} = ${chosenConversion.factor} ${chosenConversion.to_unit} (version ${chosenConversion.version}).`
              : lot && fromLot.length === 0
                ? `Priced per ${lot.unit}. To price in another unit, the owner records a conversion in Settings.`
                : undefined
          }
        />
        <ChoiceGroup<PaymentMode>
          id={IDS["payment_mode"]}
          legend="Payment"
          name="payment_mode"
          value={mode}
          onChange={setMode}
          columns={2}
          error={form.errors["payment_mode"]}
          options={(["credit", "cash", "upi", "bank"] as const).map((m) => ({
            value: m,
            label: MODE_LABELS[m],
            description: m === "credit" ? "Buyer pays later" : "Paid now",
          }))}
        />
        {mode && mode !== "credit" ? (
          <TextField
            id={IDS["amount_received_paise"]}
            label="Amount received now"
            optional
            prefix="₹"
            inputMode="decimal"
            hint="Leave blank if the full amount was paid. A smaller amount leaves the rest as buyer due."
            value={received}
            onChange={(e) => setReceived(e.target.value)}
            error={form.errors["amount_received_paise"]}
          />
        ) : null}
        <Button type="submit" block className="min-h-14 text-lg" loading={form.pending} loadingText="Making preview…">
          Preview sale
        </Button>
      </form>
    </>
  );
}
