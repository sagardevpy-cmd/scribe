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
        Undone{state.reversalRef ? ` (${state.reversalRef})` : ""}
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
      loadingText="Undoing…"
      aria-label={`Undo ${label}`}
      data-testid="recorded-undo"
    >
      Undo
    </Button>
  );
}

function Row({ r }: { r: RecordedItem }) {
  const state = useUndo(r);
  const kind = KIND_LABELS[r.kind] ?? r.kind.replace(/_/g, " ");
  const label = `${kind} ${r.receipt_ref ?? ""}`.trim();
  const strike = state.undone ? "line-through text-stone-500" : "";
  return (
    <tr className="border-b border-stone-200 align-top" data-testid="recorded-row" data-kind={r.kind} data-undone={state.undone || undefined}>
      <td className={`px-2 py-2 font-semibold ${strike}`}>{kind}</td>
      <td className={`px-2 py-2 ${strike}`}>{partyText(r.party)}</td>
      <td className={`px-2 py-2 ${strike}`}>{itemText(r)}</td>
      <td className={`tabular px-2 py-2 text-right ${strike}`}>{rateText(r)}</td>
      <td className={`tabular px-2 py-2 text-right font-semibold ${strike}`}>{r.amount_paise ? formatPaise(r.amount_paise.replace(/^-/, "")) : "—"}</td>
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
    <li className="rounded-xl border border-stone-200 bg-white p-3" data-testid="recorded-card" data-kind={r.kind} data-undone={state.undone || undefined}>
      <div className="flex items-start justify-between gap-2">
        <p className={`font-semibold ${strike}`}>
          {kind}
          {r.receipt_ref ? (
            <span className="ml-2">
              <RefBadge>{r.receipt_ref}</RefBadge>
            </span>
          ) : null}
        </p>
        <UndoButton state={state} label={label} />
      </div>
      <dl className={`mt-1 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-sm ${strike}`}>
        <dt className="text-stone-600">Party</dt>
        <dd className="min-w-0 break-words">{partyText(r.party)}</dd>
        <dt className="text-stone-600">Item</dt>
        <dd className="min-w-0 break-words">{itemText(r)}</dd>
        <dt className="text-stone-600">Rate</dt>
        <dd className="tabular">{rateText(r)}</dd>
        <dt className="text-stone-600">Amount</dt>
        <dd className="tabular font-semibold">{r.amount_paise ? formatPaise(r.amount_paise.replace(/^-/, "")) : "—"}</dd>
        <dt className="text-stone-600">Mode</dt>
        <dd>{modeText(r.payment_mode)}</dd>
      </dl>
      {state.error ? <p className="mt-1 text-sm font-semibold text-red-800">{state.error}</p> : null}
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
    <section aria-label="Recorded" className="mt-3" data-testid="recorded">
      <h4 className="flex items-center gap-2 text-base font-bold text-brand-900">
        <span className="inline-flex size-6 items-center justify-center rounded-full bg-brand-800 text-sm text-white" aria-hidden="true">
          ✓
        </span>
        Recorded
      </h4>
      <p className="text-sm text-stone-700">Saved automatically. To fix one, say “galat hai, hata do” or tap Undo; the original stays in the history.</p>
      {wide ? (
      <div className="mt-2 overflow-x-auto">
        <table className="w-full border-collapse text-left text-sm">
          <caption className="sr-only">Entries recorded from this note</caption>
          <thead>
            <tr className="border-b border-stone-300 text-stone-600">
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
