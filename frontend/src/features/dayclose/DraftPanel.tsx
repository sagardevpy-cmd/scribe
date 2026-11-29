import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { ApiError } from "../../api/client";
import { api } from "../../api/endpoints";
import type { Draft, Receipt } from "../../api/types";
import { EffectsList, JournalTable, WarningsList } from "../../components/draft/PreviewParts";
import { Alert, Button, Card, RefBadge } from "../../components/ui";
import { formatTime, minutesUntil } from "../../lib/format";
import { idempotencyKeyFor } from "../../lib/idempotency";
import { useWorkspace } from "../../state/workspace";

function isDraft(value: unknown): value is Draft {
  return Boolean(value && typeof value === "object" && "id" in value && "revision" in value && "preview_hash" in value);
}

interface DraftPanelProps {
  draft: Draft;
  title: string;
  confirmLabel: string;
  children?: ReactNode;
  blockedReason?: string | null;
  onDraftChange: (draft: Draft) => void;
  onDone: (receipt: Receipt) => void;
  onCancelled?: () => void;
  invalidate?: readonly unknown[][];
  showJournal?: boolean;
  danger?: boolean;
}

export function DraftPanel({
  draft,
  title,
  confirmLabel,
  children,
  blockedReason,
  onDraftChange,
  onDone,
  onCancelled,
  invalidate = [],
  showJournal = true,
  danger = false,
}: DraftPanelProps) {
  const ws = useWorkspace();
  const queryClient = useQueryClient();
  const [notice, setNotice] = useState<{ tone: "warning" | "error" | "info"; text: string } | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    headingRef.current?.focus();
  }, [draft.id]);

  const afterSuccess = async (receipt: Receipt) => {
    await Promise.all(invalidate.map((key) => queryClient.invalidateQueries({ queryKey: key })));
    onDone(receipt);
  };

  const confirm = useMutation({
    mutationFn: (d: Draft) => api.confirmDraft(ws.workspaceId, d.id, d.revision, d.preview_hash, idempotencyKeyFor(d.id, d.revision)),
    onSuccess: (res) => afterSuccess(res.receipt),
    onError: (error) => {
      if (!(error instanceof ApiError)) {
        setNotice({ tone: "error", text: "Something went wrong. Please try again." });
        return;
      }
      const fresh = error.details["draft"];
      if ((error.code === "preview_changed" || error.code === "stale_revision") && isDraft(fresh)) {
        onDraftChange(fresh);
        setNotice({ tone: "warning", text: "Something changed since this preview. Check the updated preview and confirm again." });
        return;
      }
      if (error.code === "network_error") {
        setNotice({
          tone: "warning",
          text: "We do not know if your confirmation arrived. Press confirm again when you are back online — it will not save twice.",
        });
        return;
      }
      setNotice({ tone: "error", text: error.message });
    },
  });

  const cancel = useMutation({
    mutationFn: () => api.cancelDraft(ws.workspaceId, draft.id),
    onSuccess: () => onCancelled?.(),
    onError: (e) => setNotice({ tone: "error", text: e.message }),
  });

  if (draft.status === "committed" && draft.receipt) {
    return (
      <Alert tone="success" title="Saved">
        {draft.receipt.summary} <RefBadge>{draft.receipt.short_ref}</RefBadge>
      </Alert>
    );
  }

  const expired = minutesUntil(draft.expires_at) < 0;
  const open = draft.status === "awaiting_confirmation";
  const canConfirm = open && !expired && draft.can_confirm && !blockedReason;
  const reason = blockedReason
    ? blockedReason
    : expired
      ? "This preview has expired. Make a new preview."
      : !open
        ? `This draft is ${draft.status.replace(/_/g, " ")}.`
        : !draft.can_confirm
          ? "This cannot be confirmed yet. Resolve the items above."
          : null;
  const reasonId = `reason-${draft.id}`;

  return (
    <Card labelledBy={`panel-${draft.id}`} className="border-2 border-amber-500">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id={`panel-${draft.id}`} ref={headingRef} tabIndex={-1} className="text-lg font-bold">
          {title}
        </h2>
        <span className="rounded-full border border-amber-600 bg-amber-100 px-3 py-1 text-sm font-bold text-amber-950">Draft · not saved yet</span>
      </div>
      {draft.preview.summary ? <p className="mt-2 text-stone-800">{draft.preview.summary}</p> : null}
      <div className="mt-3 flex flex-col gap-3">
        {children}
        <WarningsList warnings={draft.preview.warnings ?? []} />
        <EffectsList effects={draft.preview.effects ?? []} />
        {showJournal && (draft.preview.journal_lines ?? []).length > 0 ? <JournalTable lines={draft.preview.journal_lines ?? []} /> : null}
      </div>
      <div aria-live="polite" className="mt-3">
        {notice ? <Alert tone={notice.tone}>{notice.text}</Alert> : null}
      </div>
      <p className="mt-3 text-sm text-stone-700">
        Nothing is saved until you confirm. Valid until {formatTime(draft.expires_at)}.
      </p>
      <div className="mt-3 flex flex-col gap-2 sm:flex-row">
        <Button
          variant={danger ? "danger" : "primary"}
          block
          onClick={() => confirm.mutate(draft)}
          disabled={!canConfirm}
          loading={confirm.isPending}
          loadingText="Saving…"
          aria-describedby={reason ? reasonId : undefined}
        >
          {confirmLabel}
        </Button>
        {open || draft.status === "blocked" ? (
          <Button variant="secondary" block onClick={() => cancel.mutate()} loading={cancel.isPending} loadingText="Cancelling…">
            Cancel draft
          </Button>
        ) : null}
      </div>
      {reason ? (
        <p id={reasonId} className="mt-2 text-sm font-semibold text-stone-800">
          {reason}
        </p>
      ) : null}
    </Card>
  );
}
