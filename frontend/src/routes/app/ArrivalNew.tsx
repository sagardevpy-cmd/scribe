import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { useNavigate, useParams } from "react-router";
import { isApiError } from "../../api/client";
import { api, queryKeys } from "../../api/endpoints";
import type { CreateArrivalRequest, Lot } from "../../api/types";
import { Alert, Button, Card, ErrorSummary, Loading, PageTitle, RefBadge, TextField } from "../../components/ui";
import { snapshotCharges } from "../../lib/charges";
import { formatQuantity, isUnit, isWholeUnit, UNIT_LABELS, validateQuantity } from "../../lib/decimal";
import { rupeesToPaise } from "../../lib/money";
import { useLot } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";

export function ArrivalNew() {
  const { lotId = "" } = useParams();
  const ws = useWorkspace();
  const lot = useLot(ws.workspaceId, lotId);
  if (lot.isPending) return <Loading label="Loading lot…" />;
  if (lot.isError) return <Alert tone="error">{lot.error.message}</Alert>;
  return <ArrivalForm lot={lot.data} />;
}

type Errors = Partial<Record<"quantity" | "transport", string>>;

function ArrivalForm({ lot }: { lot: Lot }) {
  const ws = useWorkspace();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [quantity, setQuantity] = useState("");
  const [transport, setTransport] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const summaryRef = useRef<HTMLDivElement>(null);
  const charges = snapshotCharges(lot.charge_snapshot, ws.workspace?.charges);
  const needsTransport = charges.transport?.basis === "per_lot_confirmed";
  const unit = isUnit(lot.unit) ? lot.unit : null;

  const create = useMutation({
    mutationFn: (body: CreateArrivalRequest) => api.createArrivalDraft(ws.workspaceId, lot.id, body),
    onSuccess: async (draft) => {
      queryClient.setQueryData(queryKeys.draft(draft.id), draft);
      await navigate(ws.path(`drafts/${draft.id}`));
    },
    onError: (error) => {
      if (isApiError(error, "validation_failed")) setErrors({ quantity: error.fields["quantity"], transport: error.fields["transport_paise"] });
      window.setTimeout(() => summaryRef.current?.focus(), 0);
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    const errs: Errors = {};
    let qty: string | null = null;
    if (unit) {
      const r = validateQuantity(quantity, unit);
      if (r.ok) qty = r.value;
      else errs.quantity = r.error;
    } else if (/^\d+(\.\d{1,3})?$/.test(quantity.trim())) qty = quantity.trim();
    else errs.quantity = "Enter the quantity.";
    let transportPaise: string | undefined;
    if (needsTransport) {
      const r = rupeesToPaise(transport, { allowZero: true });
      if (r.ok) transportPaise = r.paise;
      else errs.transport = transport.trim() ? r.error : "Enter the transport amount (0 if none).";
    }
    setErrors(errs);
    if (Object.keys(errs).length || !qty) {
      window.setTimeout(() => summaryRef.current?.focus(), 0);
      return;
    }
    const body: CreateArrivalRequest = { quantity: qty };
    if (transportPaise !== undefined) body.transport_paise = transportPaise;
    create.mutate(body);
  }

  const summary = (Object.entries(errors) as [string, string | undefined][])
    .filter((e): e is [string, string] => Boolean(e[1]))
    .map(([k, message]) => ({ id: k === "quantity" ? "arrival-quantity" : "arrival-transport", message }));

  return (
    <>
      <PageTitle sub="A separate delivery is added to this lot. The first delivery is not changed.">Add another delivery</PageTitle>
      <Card className="mb-4">
        <p className="flex flex-wrap items-center gap-2 font-bold">
          {lot.crop} <RefBadge>{lot.short_ref}</RefBadge>
        </p>
        <p className="text-stone-700">
          {lot.farmer.display_name} ({lot.farmer.short_ref}) · {formatQuantity(lot.available_quantity, lot.unit)} available now
        </p>
      </Card>
      <form onSubmit={submit} noValidate className="flex flex-col gap-5">
        <ErrorSummary errors={summary} focusRef={summaryRef} />
        <TextField
          id="arrival-quantity"
          label={`Quantity in ${unit ? UNIT_LABELS[unit].many : lot.unit}`}
          inputMode={unit && isWholeUnit(unit) ? "numeric" : "decimal"}
          hint={unit && isWholeUnit(unit) ? "Whole number" : "Up to 3 decimals"}
          value={quantity}
          onChange={(e) => setQuantity(e.target.value)}
          error={errors.quantity}
          autoComplete="off"
        />
        {needsTransport ? (
          <TextField
            id="arrival-transport"
            label="Transport amount for this delivery"
            prefix="₹"
            inputMode="decimal"
            hint="Enter 0 if none."
            value={transport}
            onChange={(e) => setTransport(e.target.value)}
            error={errors.transport}
            autoComplete="off"
          />
        ) : null}
        {create.error && !isApiError(create.error, "validation_failed") ? <Alert tone="error">{create.error.message}</Alert> : null}
        <Button type="submit" block loading={create.isPending} loadingText="Preparing preview…">
          Preview
        </Button>
      </form>
    </>
  );
}
