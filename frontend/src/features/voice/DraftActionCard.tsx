import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { ApiError } from "../../api/client";
import { api, queryKeys } from "../../api/endpoints";
import type { Draft } from "../../api/types";
import { Alert, Button } from "../../components/ui";
import { EffectsList, WarningsList } from "../../components/draft/PreviewParts";
import { idempotencyKeyFor } from "../../lib/idempotency";
import { DraftExtension } from "../sales/draftExtensions";
import { hasDraftExtension } from "../sales/draftKinds";
import { GenericPreviewFields } from "../sales/GenericPreviewFields";
import { KIND_LABELS } from "./kindLabels";

/** Owner reviews (corrections, merges, day close) show their impact preview without an extra tap. */
const OPEN_BY_DEFAULT = new Set(["amendment", "party_merge", "day_close"]);

/** D41: the only draft kinds that still need an explicit Confirm tap on the Speak screen. */
const TAP_CONFIRM_KINDS = new Set(["party_merge"]);
import { useWorkspace } from "../../state/workspace";


function errorText(error: unknown): string {
  if (!(error instanceof ApiError)) return "Something went wrong. Nothing was saved.";
  switch (error.code) {
    case "preview_changed":
      return "Something changed since this preview, so nothing was saved. Check the updated card and confirm again.";
    case "stale_revision":
      return "This draft was changed (for example by a voice correction). Check the latest version and confirm again.";
    case "draft_expired":
      return "This preview expired after 30 minutes. Nothing was saved. Open it to refresh the numbers.";
    case "network_error":
      return "Could not reach the server. We don't know if it arrived — press Confirm again; it will not save twice.";
    case "forbidden":
      return "Your role does not allow this. Ask the owner.";
    default:
      return error.message;
  }
}

/** One open draft from a voice note. D41: normally it is waiting for an answer; an owner merge keeps Confirm / Cancel. */
export function DraftActionCard({ draftId, onSettled }: { draftId: string; onSettled?: () => void }) {
  const ws = useWorkspace();
  const queryClient = useQueryClient();
  const key = queryKeys.draft(draftId);
  const draft = useQuery({ queryKey: key, queryFn: () => api.draft(ws.workspaceId, draftId) });
  const [error, setError] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(id);
  }, []);
  const setDraft = (d: Draft) => queryClient.setQueryData(key, d);

  const confirm = useMutation({
    mutationFn: (d: Draft) => api.confirmDraft(ws.workspaceId, d.id, d.revision, d.preview_hash, idempotencyKeyFor(d.id, d.revision)),
    onSuccess: async (res) => {
      setError(null);
      setDraft({ ...res.draft, receipt: res.draft.receipt ?? res.receipt });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["workspace", ws.workspaceId] }),
        queryClient.invalidateQueries({ queryKey: ["views", ws.workspaceId] }),
      ]);
      onSettled?.();
    },
    onError: (e) => {
      if (e instanceof ApiError && e.code === "preview_changed" && e.details["draft"]) setDraft(e.details["draft"] as Draft);
      else void draft.refetch();
      setError(errorText(e));
    },
  });
  const cancel = useMutation({
    mutationFn: () => api.cancelDraft(ws.workspaceId, draftId),
    onSuccess: (d) => {
      setError(null);
      setDraft(d);
      onSettled?.();
    },
    onError: (e) => setError(errorText(e)),
  });
  const patch = useMutation({
    mutationFn: (args: { d: Draft; changes: Record<string, unknown> }) => api.patchDraft(ws.workspaceId, args.d.id, args.d.revision, args.changes),
    onSuccess: (d) => {
      setError(null);
      setDraft(d);
    },
    onError: (e) => setError(errorText(e)),
  });

  const d = draft.data;
  if (!d) {
    return (
      <div className="rounded-xl border-2 border-stone-300 bg-white p-3" data-testid="job-draft">
        <p className="text-sm font-semibold">{draft.isError ? "Could not load this draft." : "Loading draft…"}</p>
      </div>
    );
  }
  const kindLabel = KIND_LABELS[d.kind] ?? d.kind.replace(/_/g, " ");
  const saved = d.status === "committed";
  const open = d.status === "awaiting_confirmation" || d.status === "blocked";
  const missing = d.preview.missing_fields ?? [];
  const expired = open && new Date(d.expires_at).getTime() < now;
  // D41: entries are recorded by the server; only an owner merge (irreversible) keeps an explicit tap here.
  const tapToConfirm = TAP_CONFIRM_KINDS.has(d.kind);
  const canConfirm = d.status === "awaiting_confirmation" && d.can_confirm && missing.length === 0 && !expired && d.workspace_id === ws.workspaceId;
  const statusLabel = saved
    ? `Saved · receipt ${d.receipt?.short_ref ?? ""}`
    : d.status === "cancelled"
      ? "Cancelled · nothing saved"
      : d.status === "superseded"
        ? "Replaced by a newer version"
        : expired || d.status === "expired"
          ? "Expired · nothing saved"
          : !tapToConfirm && open
            ? "Needs your answer"
            : missing.length
              ? "Needs more details · not saved yet"
              : "Not saved yet";

  return (
    <div
      className={`rounded-xl border-2 p-3 ${saved ? "border-brand-700 bg-brand-50" : open ? "border-amber-500 bg-white" : "border-stone-300 bg-stone-50"}`}
      data-testid="job-draft"
      data-kind={d.kind}
      data-status={d.status}
    >
      <p className="flex flex-wrap items-center gap-2 text-sm font-bold">
        <span className="rounded-md bg-brand-800 px-2 py-0.5 text-white" data-testid="job-draft-kind">
          {kindLabel}
        </span>
        <span className="rounded-full bg-stone-100 px-2 py-0.5 font-semibold text-stone-800" data-testid="job-draft-status">
          {statusLabel}
        </span>
        <span className="font-normal text-stone-600">v{d.revision}</span>
      </p>
      {d.preview.summary ? <p className="mt-1 text-lg font-semibold break-words">{d.preview.summary}</p> : null}
      {missing.length ? (
        <p className="mt-1 text-sm text-stone-800">
          Missing: {missing.join(", ").replace(/_/g, " ")}. Say it in a new note, e.g. “rate teen sau tees”.
        </p>
      ) : open && !tapToConfirm ? (
        <p className="mt-1 text-sm text-stone-700">Answer the question above by voice; it is recorded as soon as it is complete.</p>
      ) : open ? (
        <p className="mt-1 text-sm text-stone-600">Check the impact below. This cannot be undone, so it needs your tap.</p>
      ) : null}
      <details className="mt-2 rounded-lg border border-stone-200 bg-white px-3" open={OPEN_BY_DEFAULT.has(d.kind) || undefined} data-testid="job-draft-details">
        <summary className="flex min-h-11 cursor-pointer items-center font-semibold text-brand-900">
          {OPEN_BY_DEFAULT.has(d.kind) ? "Impact preview" : "Show details"}
        </summary>
        <div className="flex flex-col gap-3 pb-3">
          {hasDraftExtension(d.kind) ? (
            <DraftExtension draft={d} busy={patch.isPending} disabled={!open || expired} onPatch={(changes) => patch.mutate({ d, changes })} />
          ) : (
            <GenericPreviewFields draft={d} />
          )}
          <EffectsList effects={d.preview.effects ?? []} />
          <WarningsList warnings={d.preview.warnings ?? []} />
        </div>
      </details>
      {error ? (
        <div className="mt-2">
          <Alert tone={confirm.isError && confirm.error instanceof ApiError && confirm.error.code === "preview_changed" ? "warning" : "error"}>{error}</Alert>
        </div>
      ) : null}
      <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:flex-wrap">
        {open && !expired && tapToConfirm ? (
          <Button onClick={() => confirm.mutate(d)} disabled={!canConfirm} loading={confirm.isPending} loadingText="Saving…" data-testid="draft-confirm">
            Confirm
          </Button>
        ) : null}
        {open && tapToConfirm ? (
          <Button variant="danger" onClick={() => cancel.mutate()} loading={cancel.isPending} loadingText="Cancelling…" data-testid="draft-cancel">
            Cancel
          </Button>
        ) : null}
        <Link
          to={ws.path(`drafts/${d.id}`)}
          className="inline-flex min-h-12 items-center justify-center rounded-xl border-2 border-brand-800 px-4 font-semibold text-brand-900 hover:bg-brand-50"
        >
          {saved ? "Open receipt" : "Open details"}
        </Link>
      </div>
    </div>
  );
}
