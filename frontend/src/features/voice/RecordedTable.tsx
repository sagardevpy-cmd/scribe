import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, useSyncExternalStore } from "react";
import { ApiError } from "../../api/client";
import { MODE_LABELS, type PaymentMode } from "../../api/money";
import { undoReceipt, type RecordedItem } from "../../api/voice";
import { Button, RefBadge } from "../../components/ui";
import { formatQuantity } from "../../lib/decimal";
import { idempotencyKeyFor } from "../../lib/idempotency";
import { formatPaise } from "../../lib/money";
import { useWorkspace } from "../../state/workspace";
import { KIND_LABELS } from "./kindLabels";

function partyText(p: RecordedItem["party"]): string {
  return p || "—";
}

/** Kinds the undo endpoint refuses (b-views contract): no Undo button for them. */
const NOT_UNDOABLE = new Set(["lot_carry", "lot_close", "day_close", "party_create", "amendment", "party_merge"]);

function itemText(r: RecordedItem): string {
  const qty = r.quantity ? formatQuantity(r.quantity, r.unit) : null;
  return [r.crop, qty].filter(Boolean).join(" · ") || "—";
}

function rateText(r: RecordedItem): string {
  if (!r.rate) return "—";
  return `₹${r.rate}${r.unit ? `/${r.unit}` : ""}`;
}

function modeText(m: string | null | undefined): string {
  if (!m) return "—";
  return MODE_LABELS[m as PaymentMode] ?? m.replace(/_/g, " ");
}

function useUndo(item: RecordedItem) {
  const ws = useWorkspace();
  const queryClient = useQueryClient();
  const [undone, setUndone] = useState(Boolean(item.undone));
  const [reversalRef, setReversalRef] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const undo = useMutation({
    mutationFn: () => undoReceipt(ws.workspaceId, item.draft_id, idempotencyKeyFor(`undo:${item.draft_id}`, 0)),
    onSuccess: async (res) => {
      setUndone(true);
      setReversalRef(res.receipt.short_ref);
      setError(null);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["workspace", ws.workspaceId] }),
        queryClient.invalidateQueries({ queryKey: ["views", ws.workspaceId] }),
      ]);
    },
    onError: (e) => {
      if (e instanceof ApiError && e.code === "already_amended") {
        setUndone(true);
        setError(null);
        return;
      }
      if (e instanceof ApiError && e.code === "reversal_blocked") {
        const problems = Array.isArray(e.details["problems"]) ? (e.details["problems"] as unknown[]).filter((x): x is string => typeof x === "string") : [];
        setError(`Can't undo: ${problems.length ? problems.join("; ") : e.message} Say the correction instead.`);
        return;
      }
      if (e instanceof ApiError && e.code === "day_closed") {
        setError("Today is closed, so this can't be undone here. Ask the owner to record a correction.");
        return;
      }
      if (e instanceof ApiError && e.code === "forbidden") {
        setError("Only the owner or a trusted munim can undo.");
        return;
      }
      setError(e instanceof ApiError ? e.message : "Could not undo. Try again.");
    },
  });
  return { undone, reversalRef, error, undo, undoable: !NOT_UNDOABLE.has(item.kind) };
}

function UndoButton({ state, label }: { state: ReturnType<typeof useUndo>; label: string }) {
  if (state.undone) {
    return (
      <span className="inline-flex rounded-full bg-stone-200 px-2 py-0.5 text-sm font-semibold whitespace-nowrap text-stone-800" data-testid="recorded-undone">
        वापस ले लिया{state.reversalRef ? ` (${state.reversalRef})` : ""}
      </span>
    );
  }
  if (!state.undoable) return null;
  return (
    <Button
      variant="secondary"
      className="min-h-11 px-3 py-1 text-sm"
      onClick={() => state.undo.mutate()}
      loading={state.undo.isPending}
      loadingText="वापस ले रहे हैं…"
      aria-label={`वापस लें: ${label}`}
      data-testid="recorded-undo"
    >
      वापस लें
    </Button>
  );
}

function Row({ r }: { r: RecordedItem }) {
  const state = useUndo(r);
  const kind = KIND_LABELS[r.kind] ?? r.kind.replace(/_/g, " ");
  const label = `${kind} ${r.receipt_ref ?? ""}`.trim();
  const strike = state.undone ? "line-through text-stone-500" : "";
  return (
    <tr className="border-b border-line align-top last:border-b-0 hover:bg-surface-muted" data-testid="recorded-row" data-kind={r.kind} data-undone={state.undone || undefined}>
      <td className={`px-2 py-2 font-semibold ${strike}`}>{kind}</td>
      <td className={`px-2 py-2 ${strike}`}>{partyText(r.party)}</td>
      <td className={`px-2 py-2 ${strike}`}>{itemText(r)}</td>
      <td className={`tabular px-2 py-2 text-right ${strike}`}>{rateText(r)}</td>
      <td className={`tabular px-2 py-2 text-right text-base font-bold text-stone-900 ${strike}`}>{r.amount_paise ? formatPaise(r.amount_paise.replace(/^-/, "")) : "—"}</td>
      <td className={`px-2 py-2 ${strike}`}>{modeText(r.payment_mode)}</td>
      <td className="px-2 py-2">{r.receipt_ref ? <RefBadge>{r.receipt_ref}</RefBadge> : "—"}</td>
      <td className="px-2 py-2 text-right">
        <UndoButton state={state} label={label} />
        {state.error ? <p className="mt-1 text-sm font-semibold text-red-800">{state.error}</p> : null}
      </td>
    </tr>
  );
}

function CardRow({ r }: { r: RecordedItem }) {
  const state = useUndo(r);
  const kind = KIND_LABELS[r.kind] ?? r.kind.replace(/_/g, " ");
  const label = `${kind} ${r.receipt_ref ?? ""}`.trim();
  const strike = state.undone ? "line-through text-stone-500" : "";
  return (
    <li
      className={`animate-fade-up relative overflow-hidden rounded-card border bg-white shadow-card ${state.undone ? "border-line opacity-80" : "border-brand-200"}`}
      data-testid="recorded-card"
      data-kind={r.kind}
      data-undone={state.undone || undefined}
    >
      <div className={`h-1 ${state.undone ? "bg-stone-300" : " bg-brand-900  to-saffron"}`} aria-hidden="true" />
      <div className="flex items-center gap-3 p-3">
        <div className="min-w-0 flex-1">
          <p className={`text-base font-semibold break-words text-stone-900 ${strike}`}>{r.party ? partyText(r.party) : kind}</p>
          {r.party && itemText(r) !== "—" ? <p className={`text-sm break-words text-stone-700 ${strike}`}>{itemText(r)}</p> : null}
          <span className="sr-only">
            {kind} {r.receipt_ref ?? ""} {rateText(r)} {modeText(r.payment_mode)}
          </span>
        </div>
        <p className={`tabular shrink-0 text-right text-lg font-bold text-stone-900 ${strike}`}>{r.amount_paise ? formatPaise(r.amount_paise.replace(/^-/, "")) : ""}</p>
        <UndoButton state={state} label={label} />
      </div>
      <div className="px-3">
        {state.error ? <p className="mt-1 text-sm font-semibold text-red-800">{state.error}</p> : null}
      </div>
    </li>
  );
}

const WIDE = "(min-width: 640px)";

function useWide(): boolean {
  return useSyncExternalStore(
    (cb) => {
      const mq = window.matchMedia(WIDE);
      mq.addEventListener("change", cb);
      return () => mq.removeEventListener("change", cb);
    },
    () => window.matchMedia(WIDE).matches,
    () => true,
  );
}

/** D41: what a note recorded, as a table (cards on small screens), each row with Undo. */
export function RecordedTable({ items }: { items: RecordedItem[] }) {
  const wide = useWide();
  if (!items.length) return null;
  return (
    <section aria-label="Recorded" className="mt-4 animate-fade-up rounded-card bg-brand-50/60 p-3 ring-1 ring-brand-100" data-testid="recorded">
      <h4 className="flex items-center gap-2 text-base font-bold text-brand-900">
        <span className="animate-pop inline-flex size-7 items-center justify-center rounded-full bg-brand-900 text-white shadow-raised" aria-hidden="true">
          <svg viewBox="0 0 24 24" className="size-4" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
            <path d="M5 12.5l4.5 4.5L19 7.5" />
          </svg>
        </span>
        दर्ज हो गया
      </h4>
      {wide ? (
      <div className="mt-2 overflow-x-auto rounded-card border border-line bg-white shadow-card">
        <table className="w-full border-collapse text-left text-sm">
          <caption className="sr-only">Entries recorded from this note</caption>
          <thead>
            <tr className="border-b border-line-strong bg-surface-muted text-xs tracking-wide text-stone-600 uppercase">
              <th scope="col" className="px-2 py-2 font-semibold">Type</th>
              <th scope="col" className="px-2 py-2 font-semibold">Party</th>
              <th scope="col" className="px-2 py-2 font-semibold">Item</th>
              <th scope="col" className="px-2 py-2 text-right font-semibold">Rate</th>
              <th scope="col" className="px-2 py-2 text-right font-semibold">Amount (₹)</th>
              <th scope="col" className="px-2 py-2 font-semibold">Mode</th>
              <th scope="col" className="px-2 py-2 font-semibold">Ref</th>
              <th scope="col" className="px-2 py-2">
                <span className="sr-only">Undo</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {items.map((r) => (
              <Row key={r.draft_id} r={r} />
            ))}
          </tbody>
        </table>
      </div>
      ) : (
      <ul className="mt-2 flex flex-col gap-2">
        {items.map((r) => (
          <CardRow key={r.draft_id} r={r} />
        ))}
      </ul>
      )}
    </section>
  );
}
