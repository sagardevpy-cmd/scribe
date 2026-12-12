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
      <div className="rounded-card border border-line bg-white p-3 shadow-card" data-testid="job-draft">
        <p className="text-sm font-semibold text-stone-700">{draft.isError ? "Could not load this draft." : "Loading draft…"}</p>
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
      className={`animate-fade-up relative overflow-hidden rounded-card border bg-white p-3 pt-4 shadow-card sm:p-4 sm:pt-5 ${saved ? "border-brand-600" : open ? "border-amber-400" : "border-line bg-surface-muted"}`}
      data-testid="job-draft"
      data-kind={d.kind}
      data-status={d.status}
    >
      <span
        className={`absolute inset-x-0 top-0 h-1 ${saved ? "bg-gradient-to-r from-brand-600 to-brand-500" : open ? "bg-gradient-to-r from-amber-400 to-saffron" : "bg-stone-300"}`}
        aria-hidden="true"
      />
      <p className="flex flex-wrap items-center gap-2 text-sm font-bold">
        <span className="rounded-full bg-brand-800 px-2.5 py-0.5 text-xs tracking-wide text-white uppercase" data-testid="job-draft-kind">
          {kindLabel}
        </span>
        <span
          className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 font-semibold ring-1 ${
            saved ? "bg-brand-50 text-brand-900 ring-brand-200" : open ? "bg-amber-50 text-amber-950 ring-amber-300" : "bg-stone-100 text-stone-800 ring-line"
          }`}
          data-testid="job-draft-status"
        >
          <span className={`size-1.5 rounded-full ${saved ? "bg-brand-600" : open ? "bg-saffron" : "bg-stone-500"}`} aria-hidden="true" />
          {statusLabel}
        </span>
        <span className="tabular ml-auto font-normal text-stone-600">v{d.revision}</span>
      </p>
      {d.preview.summary ? <p className="mt-2 text-lg leading-snug font-semibold break-words text-stone-900">{d.preview.summary}</p> : null}
      {missing.length ? (
        <p className="mt-1 text-sm text-stone-800">
          Missing: {missing.join(", ").replace(/_/g, " ")}. Say it in a new note, e.g. “rate teen sau tees”.
        </p>
      ) : open && !tapToConfirm ? (
        <p className="mt-1 text-sm text-stone-700">Answer the question above by voice; it is recorded as soon as it is complete.</p>
      ) : open ? (
        <p className="mt-1 text-sm text-stone-600">Check the impact below. This cannot be undone, so it needs your tap.</p>
      ) : null}
      <details className="group mt-3 rounded-control border border-line bg-surface-muted px-3 open:bg-white" open={OPEN_BY_DEFAULT.has(d.kind) || undefined} data-testid="job-draft-details">
        <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-2 font-semibold text-brand-900 [&::-webkit-details-marker]:hidden">
          {OPEN_BY_DEFAULT.has(d.kind) ? "Impact preview" : "Show details"}
          <svg viewBox="0 0 24 24" className="size-5 shrink-0 transition-transform group-open:rotate-180" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M6 9l6 6 6-6" />
          </svg>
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
          className="press inline-flex min-h-12 items-center justify-center rounded-control border-2 border-brand-700 bg-white px-4 font-semibold text-brand-900 transition-colors hover:bg-brand-50"
        >
          {saved ? "Open receipt" : "Open details"}
        </Link>
      </div>
    </div>
  );
}
