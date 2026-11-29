import { useState } from "react";
import { Link } from "react-router";
import { Alert, Button, Card, Loading, PageTitle } from "../../components/ui";
import { formatDateTime } from "../../lib/format";
import { useWorkspace } from "../../state/workspace";
import { STATE_LABELS, type FlushOutcome, type QueuedRecording } from "./queue";
import { useRecordingQueue } from "./useQueue";

const TONE: Record<string, string> = {
  neutral: "border-stone-500 bg-stone-100 text-stone-900",
  progress: "border-sky-700 bg-sky-50 text-sky-950",
  action: "border-amber-600 bg-amber-100 text-amber-950",
  done: "border-brand-700 bg-brand-100 text-brand-900",
  error: "border-red-700 bg-red-50 text-red-950",
};

export function OfflineQueuePage() {
  const ws = useWorkspace();
  const userId = ws.me.user.id;
  const { queue, items, lastSync, loaded, available } = useRecordingQueue(userId, ws.workspaceId);
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<FlushOutcome | null>(null);

  async function sendNow() {
    setBusy(true);
    try {
      const o = await queue.flush(userId, ws.workspaceId);
      await queue.refreshStatuses(userId, ws.workspaceId);
      setOutcome(o);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageTitle sub="Recordings that could not be sent are kept on this device for this business only.">Unsent recordings</PageTitle>
      <p className="mb-3 text-sm text-stone-700" data-testid="last-sync">
        Last checked with the server: {lastSync ? formatDateTime(lastSync) : "not yet"}
      </p>
      {!available ? (
        <Alert tone="warning" live={false}>
          This browser cannot store recordings offline. Keep the page open until each recording finishes uploading.
        </Alert>
      ) : null}
      <div aria-live="polite">
        {outcome ? (
          outcome.needsAuth ? (
            <Alert tone="warning">
              Sign in again to send the remaining recordings. They stay on this device and will be sent with the same request ID, so nothing is
              recorded twice.
            </Alert>
          ) : (
            <Alert tone={outcome.failed ? "warning" : "info"}>
              Sent {outcome.sent}, still waiting {outcome.pending}, not accepted {outcome.failed}.
            </Alert>
          )
        ) : null}
      </div>
      {!loaded ? (
        <Loading />
      ) : items.length === 0 ? (
        <Card>
          <p className="text-stone-700" data-testid="queue-empty">
            No unsent recordings.
          </p>
        </Card>
      ) : (
        <>
          <Button block className="mb-3" onClick={() => void sendNow()} loading={busy} loadingText="Sending…">
            Send now
          </Button>
          <ul className="flex flex-col gap-2" data-testid="queue-list">
            {items.map((r) => (
              <QueueItem key={r.id} rec={r} onRetry={() => void queue.retry(r.id)} onRemove={() => void queue.remove(r.id)} />
            ))}
          </ul>
        </>
      )}
      <p className="mt-4 text-sm text-stone-700">
        Device storage is not a backup — the browser may clear it. A recording counts as saved only after you confirm its draft and get a receipt.
      </p>
    </>
  );
}

function QueueItem({ rec, onRetry, onRemove }: { rec: QueuedRecording; onRetry: () => void; onRemove: () => void }) {
  const ws = useWorkspace();
  const [confirmRemove, setConfirmRemove] = useState(false);
  const s = STATE_LABELS[rec.state];
  const removable = rec.state === "queued" || rec.state === "failed" || rec.state === "saved";
  return (
    <li className="rounded-2xl border border-stone-200 bg-white p-4 shadow-sm" data-testid="queue-item">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="font-semibold">Recording from {formatDateTime(rec.createdAt)}</span>
        <span className={`rounded-full border px-3 py-1 text-sm font-bold ${TONE[s.tone]}`} data-testid="queue-state">
          {s.label}
        </span>
      </div>
      <p className="text-sm text-stone-700">{s.detail}</p>
      {rec.lastError ? <p className="text-sm text-red-800">{rec.lastError}</p> : null}
      <div className="mt-2 flex flex-wrap gap-2">
        {rec.draftId && (rec.state === "awaiting_confirmation" || rec.state === "clarification") ? (
          <Link to={ws.path(`drafts/${rec.draftId}`)} className="inline-flex min-h-11 items-center font-semibold text-brand-900 underline underline-offset-4">
            Open draft
          </Link>
        ) : null}
        {rec.state === "failed" ? (
          <Button variant="secondary" onClick={onRetry}>
            Try again
          </Button>
        ) : null}
        {removable && !confirmRemove ? (
          <Button variant="ghost" onClick={() => setConfirmRemove(true)}>
            Remove from device
          </Button>
        ) : null}
        {confirmRemove ? (
          <span className="flex flex-wrap items-center gap-2">
            <span className="text-sm font-semibold">{rec.state === "saved" ? "Remove from list?" : "Delete this unsent recording?"}</span>
            <Button variant="danger" onClick={onRemove}>
              Yes, delete
            </Button>
            <Button variant="secondary" onClick={() => setConfirmRemove(false)}>
              Keep
            </Button>
          </span>
        ) : null}
      </div>
    </li>
  );
}
