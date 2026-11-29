import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { queryKeys } from "../../api/endpoints";
import { moneyApi } from "../../api/money";
import { s4api, s4keys } from "../../api/s4";
import type { Draft, Receipt } from "../../api/types";
import { Alert, Button, TextField } from "../../components/ui";
import { compareDecimal, formatQuantity, normaliseDecimal } from "../../lib/decimal";
import { useWorkspace } from "../../state/workspace";
import { DraftPanel } from "../dayclose/DraftPanel";
import { errorText, problemsOf } from "../dayclose/errors";

type Action = "carry" | "close" | "return";

const TITLES: Record<Action, { title: string; confirm: string; button: string }> = {
  carry: { title: "Carry forward to the next day", confirm: "Confirm carry forward", button: "Carry forward" },
  return: { title: "Return stock to the farmer", confirm: "Confirm return", button: "Return stock" },
  close: { title: "Close this lot", confirm: "Confirm close lot", button: "Close lot" },
};

interface Props {
  lotId: string;
  lotRef: string;
  unit: string;
  available: string;
  status: string;
  onSaved?: (receipt: Receipt) => void;
  compact?: boolean;
}

export function LotDispositionActions({ lotId, lotRef, unit, available, status, onSaved, compact = false }: Props) {
  const ws = useWorkspace();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [action, setAction] = useState<Action | null>(null);
  const [returnOpen, setReturnOpen] = useState(false);
  const [qty, setQty] = useState("");
  const [qtyError, setQtyError] = useState<string>();
  const [reason, setReason] = useState("");
  const [reasonError, setReasonError] = useState<string>();
  const [saved, setSaved] = useState<Receipt | null>(null);

  const start = useMutation({
    mutationFn: async (vars: { action: Action; quantity?: string; reason?: string }) => {
      if (vars.action === "carry") return s4api.carryDraft(ws.workspaceId, lotId);
      if (vars.action === "close") return s4api.closeLotDraft(ws.workspaceId, lotId);
      return moneyApi.createReturnDraft(ws.workspaceId, lotId, { quantity: vars.quantity ?? "", reason: vars.reason ?? "" });
    },
    onSuccess: (d, vars) => {
      setAction(vars.action);
      setDraft(d);
      setReturnOpen(false);
    },
  });

  const allowed = ws.can("settle") || ws.can("close_day") || ws.can("record_arrivals");
  if (!allowed) return null;
  if (status === "closed") return <p className="text-sm text-stone-700">This lot is closed.</p>;

  function submitReturn(e: FormEvent) {
    e.preventDefault();
    const v = normaliseDecimal(qty);
    if (!/^\d+(\.\d+)?$/.test(v) || compareDecimal(v, "0") <= 0) {
      setQtyError("Enter how much is going back, more than zero.");
      return;
    }
    if (compareDecimal(v, available) > 0) {
      setQtyError(`Only ${formatQuantity(available, unit)} is available.`);
      return;
    }
    setQtyError(undefined);
    if (reason.trim().length < 3) {
      setReasonError("Say why the goods are going back.");
      return;
    }
    setReasonError(undefined);
    start.mutate({ action: "return", quantity: v, reason: reason.trim() });
  }

  if (draft && action) {
    return (
      <DraftPanel
        draft={draft}
        title={`${TITLES[action].title} · ${lotRef}`}
        confirmLabel={TITLES[action].confirm}
        onDraftChange={setDraft}
        onCancelled={() => {
          setDraft(null);
          setAction(null);
        }}
        invalidate={[
          [...queryKeys.lot(ws.workspaceId, lotId)],
          [...queryKeys.lotsAll(ws.workspaceId)],
          [...s4keys.currentDay(ws.workspaceId)],
        ]}
        onDone={(receipt) => {
          setSaved(receipt);
          setDraft(null);
          setAction(null);
          onSaved?.(receipt);
        }}
      />
    );
  }

  return (
    <div className="flex flex-col gap-2" data-testid={`lot-actions-${lotRef}`}>
      {saved ? (
        <Alert tone="success" title="Saved">
          {saved.summary} (receipt {saved.short_ref})
        </Alert>
      ) : null}
      <div className={`grid gap-2 ${compact ? "grid-cols-1 sm:grid-cols-3" : "grid-cols-1 sm:grid-cols-3"}`}>
        <Button variant="secondary" onClick={() => start.mutate({ action: "carry" })} loading={start.isPending && start.variables?.action === "carry"} loadingText="Preparing…">
          {TITLES.carry.button}
        </Button>
        <Button variant="secondary" onClick={() => setReturnOpen((v) => !v)} aria-expanded={returnOpen} aria-controls={`return-${lotId}`}>
          {TITLES.return.button}
        </Button>
        <Button variant="secondary" onClick={() => start.mutate({ action: "close" })} loading={start.isPending && start.variables?.action === "close"} loadingText="Preparing…">
          {TITLES.close.button}
        </Button>
      </div>
      {returnOpen ? (
        <form id={`return-${lotId}`} onSubmit={submitReturn} noValidate className="flex flex-col gap-2 rounded-xl border border-stone-300 p-3">
          <TextField
            label={`Quantity going back (${unit})`}
            hint={`Available: ${formatQuantity(available, unit)}. Only the returned amount is recorded.`}
            inputMode="decimal"
            value={qty}
            onChange={(e) => setQty(e.target.value)}
            error={qtyError}
          />
          <TextField label="Why are they going back?" value={reason} onChange={(e) => setReason(e.target.value)} error={reasonError} />
          <Button type="submit" loading={start.isPending && start.variables?.action === "return"} loadingText="Preparing…">
            Preview return
          </Button>
        </form>
      ) : null}
      {start.error ? (
        <Alert tone="error">
          {errorText(start.error)}
          {problemsOf(start.error).length > 0 ? (
            <ul className="mt-1 list-disc pl-5">
              {problemsOf(start.error).map((p, i) => (
                <li key={i}>{p}</li>
              ))}
            </ul>
          ) : null}
        </Alert>
      ) : null}
    </div>
  );
}
