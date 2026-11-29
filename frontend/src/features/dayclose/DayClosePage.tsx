import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api, queryKeys } from "../../api/endpoints";
import { s4api, s4keys, type DayCloseExclusion, type DayClosePreview } from "../../api/s4";
import { useCurrentDay } from "./hooks";
import type { Draft, Receipt } from "../../api/types";
import { Alert, Button, Card, Loading, PageTitle, RefBadge, TextField } from "../../components/ui";
import { formatQuantity } from "../../lib/decimal";
import { formatDate, formatDateTime, todayInKolkata } from "../../lib/format";
import { useWorkspace } from "../../state/workspace";
import { LotDispositionActions } from "../lots-disposition/LotDispositionActions";
import { DraftPanel } from "./DraftPanel";
import { errorText } from "./errors";

const DISPOSITION_LABEL: Record<string, string> = {
  carry: "Carry forward chosen",
  return: "Return chosen",
  close: "Closed",
  sold_out: "Sold out — nothing left",
};

export function DayClosePage() {
  const ws = useWorkspace();
  if (!ws.can("close_day")) {
    return (
      <>
        <PageTitle>Close the day</PageTitle>
        <Alert tone="info" live={false} title="Only the owner can close the day">
          Closing the day locks today's records. Ask the owner to review pending work and close it. You can keep recording work until then.
        </Alert>
      </>
    );
  }
  return <DayCloseOwner />;
}

function DayCloseOwner() {
  const ws = useWorkspace();
  const queryClient = useQueryClient();
  const day = useCurrentDay(ws.workspaceId);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [exclusions, setExclusions] = useState<DayCloseExclusion[]>([]);
  const [closedReceipt, setClosedReceipt] = useState<Receipt | null>(null);

  const preview = useMutation({
    mutationFn: async (ex: DayCloseExclusion[]) => {
      if (draft && (draft.status === "awaiting_confirmation" || draft.status === "blocked")) {
        await api.cancelDraft(ws.workspaceId, draft.id).catch(() => undefined);
      }
      return s4api.dayCloseDraft(ws.workspaceId, { business_date: day.data?.business_date ?? todayInKolkata(), exclusions: ex });
    },
    onSuccess: (d) => setDraft(d),
  });

  const refresh = (ex = exclusions) => preview.mutate(ex);
  const businessDate = day.data?.business_date ?? todayInKolkata();
  const closed = day.data?.status === "closed" || day.data?.status === "closed_with_amendments";

  if (day.isPending) return <Loading label="Loading today's status…" />;

  return (
    <>
      <PageTitle sub={`Business day ${formatDate(businessDate)} (India time)`}>Close the day</PageTitle>
      {day.isError ? <Alert tone="error">{errorText(day.error)}</Alert> : null}

      {closed || closedReceipt ? (
        <Card labelledBy="closed-title" className="border-2 border-brand-700">
          <h2 id="closed-title" className="text-lg font-bold" data-testid="day-closed">
            Day closed
          </h2>
          <p className="mt-1 text-stone-800">
            {formatDate(businessDate)} is closed
            {day.data?.closed_at ? ` at ${formatDateTime(day.data.closed_at)}` : ""}
            {day.data?.closed_by_name ? ` by ${day.data.closed_by_name}` : ""}.
            {closedReceipt ? (
              <>
                {" "}
                Receipt <RefBadge>{closedReceipt.short_ref}</RefBadge>
              </>
            ) : null}
          </p>
          {day.data?.status === "closed_with_amendments" ? (
            <p className="mt-2 text-sm text-stone-700">Corrections were made after closing. The original close snapshot is kept.</p>
          ) : null}
          <p className="mt-2 text-sm text-stone-700">
            Anything recorded now needs an explicit date choice — it will not be silently added to the closed day.
          </p>
        </Card>
      ) : null}

      {!closed && !closedReceipt ? (
        <>
          <Card labelledBy="dc-intro">
            <h2 id="dc-intro" className="text-lg font-bold">
              Review before closing
            </h2>
            <p className="mt-1 text-stone-700">
              The day stays open until you close it — reminders and midnight never close it. Check pending drafts, failed recordings and
              each open lot.
            </p>
            <Button className="mt-3" block onClick={() => refresh()} loading={preview.isPending} loadingText="Checking today's work…">
              {draft ? "Check again" : "Review today's work"}
            </Button>
            {preview.error ? (
              <div className="mt-3">
                <Alert tone="error">{errorText(preview.error)}</Alert>
              </div>
            ) : null}
          </Card>

          {draft ? (
            <DayCloseReview
              busy={preview.isPending}
              draft={draft}
              exclusions={exclusions}
              onExclude={(ex) => {
                const next = [...exclusions.filter((e) => e.source_id !== ex.source_id), ex];
                setExclusions(next);
                refresh(next);
              }}
              onLotSaved={() => refresh()}
              onDraftChange={setDraft}
              onClosed={async (receipt) => {
                setClosedReceipt(receipt);
                setDraft(null);
                await queryClient.invalidateQueries({ queryKey: s4keys.currentDay(ws.workspaceId) });
              }}
              onCancelled={() => setDraft(null)}
            />
          ) : null}
        </>
      ) : null}
    </>
  );
}

interface ReviewProps {
  busy: boolean;
  draft: Draft;
  exclusions: DayCloseExclusion[];
  onExclude: (ex: DayCloseExclusion) => void;
  onLotSaved: () => void;
  onDraftChange: (d: Draft) => void;
  onClosed: (r: Receipt) => Promise<void>;
  onCancelled: () => void;
}

function DayCloseReview({ busy, draft, exclusions, onExclude, onLotSaved, onDraftChange, onClosed, onCancelled }: ReviewProps) {
  const ws = useWorkspace();
  const p = draft.preview as DayClosePreview;
  const pending = p.pending_drafts ?? [];
  const failed = p.failed_sources ?? [];
  const lots = p.open_lots ?? [];
  const charges = p.charge_issues ?? [];
  const blockers = p.blockers ?? [];
  const pendingSources = p.pending_sources ?? [];
  const excluded = new Map((p.exclusions ?? exclusions).map((e) => [e.source_id, e.reason]));
  for (const f of failed) if (f.excluded && f.exclusion_reason) excluded.set(f.id, f.exclusion_reason);
  const needsDecision = (l: (typeof lots)[number]) => l.needs_disposition ?? !l.disposition;
  const undecidedLots = lots.filter(needsDecision);
  const unresolvedFailed = failed.filter((f) => !excluded.has(f.id));

  const blockedReason =
    pending.length > 0
      ? "Confirm or cancel every pending draft first."
      : undecidedLots.length > 0
        ? "Choose what happens to every open lot first."
        : unresolvedFailed.length > 0
          ? "Retry or exclude each failed recording first."
          : pendingSources.length > 0
            ? "Wait for messages that are still being processed."
          : blockers.length > 0
            ? blockers[0]!
            : null;

  return (
    <div
      className={`mt-4 flex flex-col gap-4 ${busy ? "pointer-events-none opacity-60" : ""}`}
      aria-busy={busy}
      inert={busy}
      data-testid="dc-review"
    >
      {busy ? <p className="sr-only" role="status">Checking today's work again…</p> : null}
      <Card labelledBy="dc-pending">
        <h2 id="dc-pending" className="text-lg font-bold">
          Pending drafts <span className="tabular">({pending.length})</span>
        </h2>
        {pending.length === 0 ? (
          <p className="text-stone-700">No pending drafts.</p>
        ) : (
          <>
            <p className="text-sm text-stone-700">Each draft must be confirmed or cancelled. Closing the day never confirms them for you.</p>
            <ul className="mt-2 divide-y divide-stone-200">
              {pending.map((d) => (
                <li key={d.id} className="py-2">
                  <Link className="inline-flex min-h-11 items-center font-semibold text-brand-900 underline underline-offset-4" to={ws.path(`drafts/${d.id}`)}>
                    {d.summary || d.kind.replace(/_/g, " ")}
                  </Link>
                  {d.created_at ? <span className="block text-sm text-stone-600">Started {formatDateTime(d.created_at)}</span> : null}
                </li>
              ))}
            </ul>
          </>
        )}
      </Card>

      {pendingSources.length > 0 ? (
        <Alert tone="warning" live={false} title={`${pendingSources.length} message(s) still being processed`}>
          Wait for them to finish, then check again. They are not counted as saved.
        </Alert>
      ) : null}

      <Card labelledBy="dc-failed">
        <h2 id="dc-failed" className="text-lg font-bold">
          Recordings that failed <span className="tabular">({failed.length})</span>
        </h2>
        {failed.length === 0 ? (
          <p className="text-stone-700">No failed recordings.</p>
        ) : (
          <ul className="mt-2 flex flex-col gap-3">
            {failed.map((f) => (
              <FailedSourceRow key={f.id} source={f} excludedReason={excluded.get(f.id)} onExclude={onExclude} />
            ))}
          </ul>
        )}
      </Card>

      <Card labelledBy="dc-lots">
        <h2 id="dc-lots" className="text-lg font-bold">
          Open lots <span className="tabular">({lots.length})</span>
        </h2>
        {lots.length === 0 ? (
          <p className="text-stone-700">No open lots need a decision.</p>
        ) : (
          <ul className="mt-2 flex flex-col gap-4">
            {lots.map((l) => (
              <li key={l.id} className="rounded-xl border border-stone-200 p-3" data-testid="dc-lot" data-lot-ref={l.short_ref}>
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <Link to={ws.path(`lots/${l.id}`)} className="inline-flex min-h-11 items-center gap-2 font-semibold text-brand-900 underline underline-offset-4">
                    {l.crop} <RefBadge>{l.short_ref}</RefBadge>
                  </Link>
                  <span className="tabular font-semibold">{formatQuantity(l.available_quantity, l.unit)} left</span>
                </div>
                {l.farmer_name ? <p className="text-sm text-stone-600">Farmer: {l.farmer_name}</p> : null}
                {!needsDecision(l) ? (
                  <p className="mt-1 font-semibold text-brand-900">{DISPOSITION_LABEL[l.disposition ?? ""] ?? l.disposition}</p>
                ) : (
                  <div className="mt-2">
                    <p className="mb-2 text-sm font-semibold text-amber-900">Needs a decision</p>
                    <LotDispositionActions
                      lotId={l.id}
                      lotRef={l.short_ref}
                      unit={l.unit}
                      available={l.available_quantity}
                      status="open"
                      onSaved={onLotSaved}
                    />
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card labelledBy="dc-charges">
        <h2 id="dc-charges" className="text-lg font-bold">
          Charges
        </h2>
        {charges.length === 0 ? (
          <p className="text-stone-700">All charges are complete.</p>
        ) : (
          <ul className="mt-1 list-disc pl-5">
            {charges.map((c, i) => (
              <li key={i}>
                {c.short_ref ? <RefBadge>{c.short_ref}</RefBadge> : null} {c.message}
              </li>
            ))}
          </ul>
        )}
      </Card>

      {blockers.length > 0 ? (
        <Alert tone="warning" title="Before you can close" live={false}>
          <ul className="list-disc pl-5">
            {blockers.map((b, i) => (
              <li key={i}>{b}</li>
            ))}
          </ul>
        </Alert>
      ) : null}

      <DraftPanel
        draft={draft}
        title="Close the day"
        confirmLabel="Close day"
        danger
        showJournal={false}
        blockedReason={blockedReason}
        onDraftChange={onDraftChange}
        onCancelled={onCancelled}
        invalidate={[[...queryKeys.lotsAll(ws.workspaceId)], [...s4keys.currentDay(ws.workspaceId)]]}
        onDone={(r) => void onClosed(r)}
      >
        {excluded.size > 0 ? (
          <Alert tone="warning" live={false} title="Excluded recordings will be shown as exceptions">
            Excluded recordings are not marked as processed. They stay visible in the close snapshot with your reason.
          </Alert>
        ) : null}
      </DraftPanel>
    </div>
  );
}

function FailedSourceRow({
  source,
  excludedReason,
  onExclude,
}: {
  source: NonNullable<DayClosePreview["failed_sources"]>[number];
  excludedReason: string | undefined;
  onExclude: (ex: DayCloseExclusion) => void;
}) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string>();
  return (
    <li className="rounded-xl border border-stone-200 p-3">
      <p className="font-semibold">{source.summary ?? `${(source.kind ?? source.source_type ?? "Message").replace(/_/g, " ")}`}</p>
      {source.received_at ? <p className="text-sm text-stone-600">Received {formatDateTime(source.received_at)}</p> : null}
      {source.error ? <p className="text-sm text-red-800">{source.error}</p> : null}
      {excludedReason ? (
        <p className="mt-1 text-sm font-semibold text-amber-900">Excluded from close: {excludedReason}</p>
      ) : open ? (
        <form
          className="mt-2 flex flex-col gap-2"
          noValidate
          onSubmit={(e) => {
            e.preventDefault();
            if (reason.trim().length < 3) {
              setError("Write why this recording is being left out.");
              return;
            }
            onExclude({ source_id: source.id, reason: reason.trim() });
          }}
        >
          <TextField label="Reason for leaving it out" value={reason} onChange={(e) => setReason(e.target.value)} error={error} />
          <Button type="submit" variant="secondary">
            Exclude with this reason
          </Button>
        </form>
      ) : (
        <Button variant="secondary" className="mt-2" onClick={() => setOpen(true)}>
          Exclude from close…
        </Button>
      )}
    </li>
  );
}
