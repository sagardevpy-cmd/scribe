import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { isFieldError } from "../../api/client";
import { api, queryKeys } from "../../api/endpoints";
import type { AdvanceContext, Charges, CreateLotRequest, Party } from "../../api/types";
import { FarmerPicker } from "../../components/records/FarmerPicker";
import { Alert, Button, ChoiceGroup, ErrorSummary, Loading, PageTitle, SelectField, TextField } from "../../components/ui";
import { isWholeUnit, UNIT_LABELS, UNITS, validateQuantity, type Unit } from "../../lib/decimal";
import { rupeesToPaise } from "../../lib/money";
import { useParty } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";
import { MergedPartyNotice } from "../../features/sales/MergedPartyNotice";

const CROPS = ["Tomato", "Onion", "Potato", "Cauliflower", "Cabbage", "Brinjal", "Okra", "Green chilli", "Capsicum", "Peas", "Carrot", "Cucumber"];

type FieldKey = "farmer" | "crop" | "quantity" | "unit" | "advance" | "advance_amount" | "transport" | "labour_flat";
type Errors = Partial<Record<FieldKey, string>>;

const FIELD_IDS: Record<FieldKey, string> = {
  farmer: "farmer",
  crop: "lot-crop",
  quantity: "lot-quantity",
  unit: "lot-unit",
  advance: "lot-advance",
  advance_amount: "lot-advance-amount",
  transport: "lot-transport",
  labour_flat: "lot-labour",
};

const SERVER_FIELD_MAP: Record<string, FieldKey> = {
  farmer_id: "farmer",
  crop: "crop",
  quantity: "quantity",
  unit: "unit",
  advance_context: "advance",
  "advance_context.amount_paise": "advance_amount",
  transport_paise: "transport",
  labour_flat_paise: "labour_flat",
};

export function LotNew() {
  const ws = useWorkspace();
  const [params] = useSearchParams();
  const prefillId = params.get("farmer");
  const prefill = useParty(ws.workspaceId, prefillId);

  if (!ws.workspace) return <Loading label="Loading business settings…" />;
  if (prefillId && prefill.isPending) return <Loading label="Loading farmer…" />;
  return <LotForm charges={ws.workspace.charges} initialFarmer={prefill.data?.roles.includes("farmer") ? prefill.data : null} />;
}

function LotForm({ charges, initialFarmer }: { charges: Charges; initialFarmer: Party | null }) {
  const ws = useWorkspace();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [farmer, setFarmer] = useState<Party | null>(initialFarmer);
  const [crop, setCrop] = useState("");
  const [quantity, setQuantity] = useState("");
  const [unit, setUnit] = useState<Unit | "">("");
  const [advance, setAdvance] = useState<AdvanceContext["kind"] | "">("");
  const [advanceAmount, setAdvanceAmount] = useState("");
  const [transport, setTransport] = useState("");
  const [labourFlat, setLabourFlat] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const summaryRef = useRef<HTMLDivElement>(null);

  const needsTransport = charges.transport.basis === "per_lot_confirmed";
  const needsLabourFlat = charges.labour.basis === "flat_per_lot";
  const labourUnitMismatch = charges.labour.basis === "per_unit" && unit !== "" && charges.labour.unit !== unit;

  const create = useMutation({
    mutationFn: (body: CreateLotRequest) => api.createLotDraft(ws.workspaceId, body),
    onSuccess: async (draft) => {
      queryClient.setQueryData(queryKeys.draft(draft.id), draft);
      await navigate(ws.path(`drafts/${draft.id}`));
    },
    onError: (error) => {
      if (isFieldError(error)) {
        const mapped: Errors = {};
        for (const [k, v] of Object.entries(error.fields)) {
          const key = SERVER_FIELD_MAP[k];
          if (key) mapped[key] = v;
        }
        setErrors(mapped);
      }
      window.setTimeout(() => summaryRef.current?.focus(), 0);
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    const errs: Errors = {};
    if (!farmer) errs.farmer = "Choose the farmer.";
    if (!crop.trim()) errs.crop = "Enter the crop.";
    if (!unit) errs.unit = "Choose the unit.";
    let qty: string | null = null;
    if (unit) {
      const r = validateQuantity(quantity, unit);
      if (r.ok) qty = r.value;
      else errs.quantity = r.error;
    } else if (!quantity.trim()) errs.quantity = "Enter the quantity.";
    let advanceContext: AdvanceContext | null = null;
    if (!advance) errs.advance = "Choose whether there is an advance.";
    else if (advance === "new_cash") {
      const r = rupeesToPaise(advanceAmount);
      if (r.ok) advanceContext = { kind: "new_cash", amount_paise: r.paise };
      else errs.advance_amount = r.error;
    } else advanceContext = { kind: advance };
    let transportPaise: string | undefined;
    if (needsTransport) {
      const r = rupeesToPaise(transport, { allowZero: true });
      if (r.ok) transportPaise = r.paise;
      else errs.transport = transport.trim() ? r.error : "Enter the transport amount (0 if none).";
    }
    let labourPaise: string | undefined;
    if (needsLabourFlat) {
      const r = rupeesToPaise(labourFlat, { allowZero: true });
      if (r.ok) labourPaise = r.paise;
      else errs.labour_flat = labourFlat.trim() ? r.error : "Enter the labour amount (0 if none).";
    }
    setErrors(errs);
    if (Object.keys(errs).length || !farmer || !qty || !unit || !advanceContext) {
      window.setTimeout(() => summaryRef.current?.focus(), 0);
      return;
    }
    const body: CreateLotRequest = { farmer_id: farmer.id, crop: crop.trim(), quantity: qty, unit, advance_context: advanceContext };
    if (transportPaise !== undefined) body.transport_paise = transportPaise;
    if (labourPaise !== undefined) body.labour_flat_paise = labourPaise;
    create.mutate(body);
  }

  const summary = (Object.entries(errors) as [FieldKey, string][]).map(([k, message]) => ({ id: FIELD_IDS[k], message }));

  return (
    <>
      <PageTitle sub="Stock does not change until you confirm the preview.">New lot arrival</PageTitle>
      <form onSubmit={submit} noValidate className="flex flex-col gap-5">
        <ErrorSummary errors={summary} focusRef={summaryRef} />
        <FarmerPicker
          workspaceId={ws.workspaceId}
          value={farmer}
          onChange={(p) => {
            setFarmer(p);
            setErrors((e) => ({ ...e, farmer: undefined }));
          }}
          error={errors.farmer}
          newPartyPath={ws.path("parties/new?role=farmer")}
        />
        <TextField id="lot-crop" label="Crop" list="crop-suggestions" value={crop} onChange={(e) => setCrop(e.target.value)} error={errors.crop} autoComplete="off" maxLength={60} />
        <datalist id="crop-suggestions">
          {CROPS.map((c) => (
            <option key={c} value={c} />
          ))}
        </datalist>
        <div className="flex flex-col gap-2">
          <div className="grid grid-cols-2 items-start gap-3">
            <SelectField
              id="lot-unit"
              label="Unit"
              value={unit}
              onChange={(e) => setUnit(e.target.value as Unit | "")}
              error={errors.unit}
              placeholder="Choose"
              options={UNITS.map((u) => ({ value: u, label: UNIT_LABELS[u].many }))}
            />
            <TextField
              id="lot-quantity"
              label="Quantity"
              inputMode={unit && isWholeUnit(unit) ? "numeric" : "decimal"}
              value={quantity}
              onChange={(e) => setQuantity(e.target.value)}
              error={errors.quantity}
              autoComplete="off"
              aria-describedby={errors.quantity ? "lot-quantity-error lot-quantity-note" : "lot-quantity-note"}
            />
          </div>
          <p id="lot-quantity-note" className="text-sm text-stone-600">
            Crates, petis and bags are counted in whole numbers. Kg and quintals can have up to 3 decimals. No weight is guessed for a crate.
          </p>
        </div>
        {labourUnitMismatch && charges.labour.basis === "per_unit" ? (
          <Alert tone="warning" live={false}>
            Your labour rate is per {charges.labour.unit}, but this lot is in {unit}. TradeScribe will not guess a conversion; the
            preview will ask how to handle labour.
          </Alert>
        ) : null}

        <ChoiceGroup
          id="lot-advance"
          name="advance"
          legend="Advance to the farmer"
          value={advance}
          onChange={setAdvance}
          error={errors.advance}
          options={[
            { value: "none", label: "No advance" },
            { value: "existing", label: "Advance already recorded earlier", description: "Just a note. Nothing new is posted." },
            { value: "new_cash", label: "Give a new cash advance now", description: "Records cash paid out to the farmer." },
          ]}
        />
        {advance === "new_cash" ? (
          <TextField id="lot-advance-amount" label="Advance amount" prefix="₹" inputMode="decimal" value={advanceAmount} onChange={(e) => setAdvanceAmount(e.target.value)} error={errors.advance_amount} autoComplete="off" />
        ) : null}

        {needsTransport ? (
          <TextField
            id="lot-transport"
            label="Transport amount for this lot"
            prefix="₹"
            inputMode="decimal"
            hint={`Paid by the ${charges.transport.basis === "per_lot_confirmed" ? charges.transport.payer : ""}. Enter 0 if none.`}
            value={transport}
            onChange={(e) => setTransport(e.target.value)}
            error={errors.transport}
            autoComplete="off"
          />
        ) : null}
        {needsLabourFlat ? (
          <TextField
            id="lot-labour"
            label="Labour amount for this lot"
            prefix="₹"
            inputMode="decimal"
            hint={`Paid by the ${charges.labour.basis === "flat_per_lot" ? charges.labour.payer : ""}. Enter 0 if none.`}
            value={labourFlat}
            onChange={(e) => setLabourFlat(e.target.value)}
            error={errors.labour_flat}
            autoComplete="off"
          />
        ) : null}

        {create.error && !isFieldError(create.error) ? <Alert tone="error">{create.error.message}</Alert> : null}
        <MergedPartyNotice error={create.error} />
        <Button type="submit" block loading={create.isPending} loadingText="Preparing preview…">
          Preview
        </Button>
      </form>
    </>
  );
}
