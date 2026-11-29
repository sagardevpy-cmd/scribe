import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { ApiError, isApiError } from "../../api/client";
import { api, queryKeys } from "../../api/endpoints";
import type { Draft, Party } from "../../api/types";
import {
  EffectsList,
  JournalTable,
  LotDraftPreview,
  OpeningDraftPreview,
  PartyDraftPreview,
  PartyIdentity,
  WarningsList,
} from "../../components/draft/PreviewParts";
import { ReceiptView } from "../../components/draft/ReceiptView";
import { Alert, Button, Card, Loading, PageTitle, TextField } from "../../components/ui";
import { fieldLabel, formatTime, minutesUntil } from "../../lib/format";
import { idempotencyKeyFor } from "../../lib/idempotency";
import { rupeesToPaise } from "../../lib/money";
import { useWorkspace } from "../../state/workspace";
import { DraftExtension, ReceiptExtras } from "../../features/sales/draftExtensions";
import { EXTENSION_TITLES, hasDraftExtension } from "../../features/sales/draftKinds";
import { GenericPreviewFields } from "../../features/sales/GenericPreviewFields";

const KNOWN_PREVIEW_KINDS = new Set<string>(["party_create", "lot_intake", "lot_arrival", "opening_balance"]);

const KIND_TITLES: Partial<Record<Draft["kind"], string>> = {
  party_create: "Check new person",
  lot_intake: "Check new lot",
  lot_arrival: "Check delivery",
  opening_balance: "Check opening balance",
  lot_carry: "Carry forward",
  lot_close: "Close lot",
  day_close: "Close the day",
  amendment: "Check correction",
  party_merge: "Check merge",
  document_delivery: "Check statement delivery",
};

type Notice = { tone: "info" | "warning" | "error" | "success"; title: string; body?: string };

function isDraft(value: unknown): value is Draft {
  return Boolean(value && typeof value === "object" && "id" in value && "revision" in value && "preview_hash" in value);
}

function StatusBadge({ draft, expired }: { draft: Draft; expired: boolean }) {
  const map: Record<string, [string, string]> = {
    awaiting_confirmation: ["Draft · not saved yet", "bg-amber-100 text-amber-950 border-amber-600"],
    blocked: ["Needs more details · not saved", "bg-amber-100 text-amber-950 border-amber-600"],
    committed: ["Saved", "bg-brand-100 text-brand-900 border-brand-700"],
    cancelled: ["Cancelled · nothing saved", "bg-stone-200 text-stone-800 border-stone-500"],
    expired: ["Expired · nothing saved", "bg-stone-200 text-stone-800 border-stone-500"],
    superseded: ["Replaced by a newer version", "bg-stone-200 text-stone-800 border-stone-500"],
  };
  const key = expired && (draft.status === "awaiting_confirmation" || draft.status === "blocked") ? "expired" : draft.status;
  const [label, cls] = map[key] ?? [draft.status, "bg-stone-200 text-stone-800 border-stone-500"];
  return (
    <span className={`inline-flex items-center rounded-full border px-3 py-1 text-sm font-bold ${cls}`} data-testid="draft-status">
      {label}
    </span>
  );
}

export function DraftPage() {
  const { draftId = "" } = useParams();
  const ws = useWorkspace();
  const query = useQuery({
    queryKey: queryKeys.draft(draftId),
    queryFn: () => api.draft(ws.workspaceId, draftId),
    refetchOnWindowFocus: (q) => q.state.data?.status !== "committed",
  });

  if (query.isPending) return <Loading label="Loading draft…" />;
  if (query.isError) {
    const err = query.error;
    if (isApiError(err, "workspace_mismatch")) {
      const target = err.details["draft_workspace_id"];
      const others = ws.memberships.filter((m) => m.workspace_id !== ws.workspaceId && (typeof target !== "string" || m.workspace_id === target));
      return (
        <>
          <PageTitle>Draft belongs to another business</PageTitle>
          <Alert tone="warning" title="This draft was started in a different business" live={false}>
            You have <strong>{ws.businessName}</strong> open. A draft always stays with the business it was started in, so it
            cannot be confirmed here. Switch back to that business to review it.
          </Alert>
          {others.length ? (
            <ul className="mt-4 flex flex-col gap-2">
              {others.map((m) => (
                <li key={m.workspace_id}>
                  <Link className="inline-flex min-h-11 items-center font-semibold text-brand-900 underline underline-offset-4" to={`/w/${m.workspace_id}/drafts/${draftId}`}>
                    Switch back to {m.workspace_name}
                  </Link>
                </li>
              ))}
            </ul>
          ) : null}
        </>
      );
    }
    return (
      <>
        <PageTitle>Draft</PageTitle>
        <Alert tone="error" title={isApiError(err, "not_found") ? "Draft not found" : "Could not load this draft"}>
          {isApiError(err, "not_found") ? "This draft does not exist in this business." : err.message}
        </Alert>
      </>
    );
  }
  return <DraftView draft={query.data} refetch={() => void query.refetch()} />;
}

function DraftView({ draft, refetch }: { draft: Draft; refetch: () => void }) {
  const ws = useWorkspace();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [notice, setNotice] = useState<Notice | null>(null);
  const [chosenNew, setChosenNew] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const noticeRef = useRef<HTMLDivElement>(null);
  const key = queryKeys.draft(draft.id);

  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 15_000);
    return () => window.clearInterval(id);
  }, []);

  useEffect(() => {
    if (notice) noticeRef.current?.focus();
  }, [notice]);

  const setDraft = (d: Draft) => queryClient.setQueryData(key, d);
  const invalidateRecords = () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: queryKeys.lotsAll(draft.workspace_id) }),
      queryClient.invalidateQueries({ queryKey: queryKeys.partiesAll(draft.workspace_id) }),
      queryClient.invalidateQueries({ queryKey: ["workspace", draft.workspace_id, "lot"] }),
      queryClient.invalidateQueries({ queryKey: ["workspace", draft.workspace_id, "party"] }),
    ]);

  const handleError = (error: Error) => {
    if (!(error instanceof ApiError)) {
      setNotice({ tone: "error", title: "Something went wrong", body: error.message });
      return;
    }
    switch (error.code) {
      case "preview_changed": {
        const fresh = error.details["draft"];
        if (isDraft(fresh)) setDraft(fresh);
        else refetch();
        setNotice({
          tone: "warning",
          title: "The result changed, so nothing was saved",
          body: "Something changed since this preview was made (for example stock or charges). Check the updated preview below and confirm again if it is right.",
        });
        return;
      }
      case "stale_revision":
        refetch();
        setNotice({ tone: "warning", title: "This draft was changed elsewhere", body: "We loaded the latest version. Check it and confirm again." });
        return;
      case "draft_expired":
        refetch();
        setNotice({
          tone: "warning",
          title: "This preview has expired",
          body: "Previews are valid for 30 minutes. Nothing was saved. Refresh the preview to check the numbers again.",
        });
        return;
      case "workspace_mismatch":
        setNotice({ tone: "error", title: "Wrong business open", body: "This draft belongs to a different business. Switch back to it to confirm." });
        return;
      case "draft_not_confirmable":
        refetch();
        setNotice({ tone: "error", title: "This draft cannot be confirmed", body: error.message });
        return;
      case "insufficient_stock":
        refetch();
        setNotice({ tone: "error", title: "Not enough stock", body: error.message });
        return;
      case "forbidden":
        setNotice({ tone: "error", title: "Not allowed", body: "Your role in this business does not allow this. Ask the owner." });
        return;
      case "network_error":
        setNotice({
          tone: "error",
          title: "Could not reach the server",
          body: "We do not know if your confirmation arrived. Press Confirm again when you are back online — it is safe and will not save twice.",
        });
        return;
      default:
        setNotice({ tone: "error", title: "Could not complete this", body: error.message });
    }
  };

  const confirm = useMutation({
    mutationFn: (d: Draft) => api.confirmDraft(ws.workspaceId, d.id, d.revision, d.preview_hash, idempotencyKeyFor(d.id, d.revision)),
    onSuccess: async (res) => {
      setDraft({ ...res.draft, receipt: res.draft.receipt ?? res.receipt });
      setNotice(null);
      await invalidateRecords();
    },
    onError: handleError,
  });

  const cancel = useMutation({
    mutationFn: () => api.cancelDraft(ws.workspaceId, draft.id),
    onSuccess: (d) => {
      setDraft(d);
      setNotice({ tone: "info", title: "Draft cancelled", body: "Nothing was saved." });
    },
    onError: handleError,
  });

  const pickExisting = useMutation({
    mutationFn: async (party: Party) => {
      await api.cancelDraft(ws.workspaceId, draft.id);
      return party;
    },
    onSuccess: async (party) => {
      await queryClient.invalidateQueries({ queryKey: key });
      await navigate(ws.path(`parties/${party.id}`));
    },
    onError: handleError,
  });

  const patch = useMutation({
    mutationFn: (changes: Record<string, unknown>) => api.patchDraft(ws.workspaceId, draft.id, draft.revision, changes),
    onSuccess: (d) => {
      setDraft(d);
      setNotice({ tone: "info", title: "Preview updated", body: "Check the new preview before confirming." });
    },
    onError: handleError,
  });

  const mismatch = draft.workspace_id !== ws.workspaceId;
  const draftBusiness = ws.memberships.find((m) => m.workspace_id === draft.workspace_id)?.workspace_name ?? "another business";
  const open = draft.status === "awaiting_confirmation" || draft.status === "blocked";
  const minutesLeft = minutesUntil(draft.expires_at, now);
  const expired = draft.status === "expired" || (open && minutesLeft < 0);
  const candidates = draft.kind === "party_create" ? (draft.preview.candidates ?? []) : [];
  const needsChoice = candidates.length > 0 && !chosenNew && open;
  const missing = draft.preview.missing_fields ?? [];
  const canConfirm = open && !expired && !mismatch && draft.can_confirm && draft.status === "awaiting_confirmation" && missing.length === 0 && !needsChoice;

  return (
    <div className="flex flex-col gap-4">
      <div>
        <PageTitle>{KIND_TITLES[draft.kind] ?? EXTENSION_TITLES[draft.kind] ?? "Check draft"}</PageTitle>
        <div className="-mt-2 flex flex-wrap items-center gap-2 text-sm text-stone-700">
          <StatusBadge draft={draft} expired={expired} />
          <span>Version {draft.revision}</span>
        </div>
        <p className="mt-1 text-sm text-stone-700">
          Business: <span className="font-semibold">{draftBusiness}</span>
        </p>
      </div>

      {notice ? (
        <Alert tone={notice.tone} title={notice.title} focusRef={noticeRef}>
          {notice.body}
        </Alert>
      ) : null}

      {mismatch ? (
        <Alert tone="warning" title={`This draft belongs to ${draftBusiness}`} live={false}>
          <p>
            You now have <strong>{ws.businessName}</strong> open. Switching business never moves a draft, so it cannot be
            confirmed here.
          </p>
          <Link to={`/w/${draft.workspace_id}/drafts/${draft.id}`} className="mt-2 inline-flex min-h-11 items-center font-semibold underline underline-offset-4">
            Switch back to {draftBusiness}
          </Link>
        </Alert>
      ) : null}

      {draft.status === "committed" && draft.receipt ? <ReceiptView receipt={draft.receipt} /> : null}
      {draft.status === "committed" && draft.receipt ? <ReceiptExtras draft={draft} receipt={draft.receipt} /> : null}

      {draft.preview.summary ? (
        <p className="text-lg font-semibold text-stone-900" data-testid="draft-summary">
          {draft.preview.summary}
        </p>
      ) : null}

      {needsChoice ? (
        <CandidateChooser
          candidates={candidates}
          busy={pickExisting.isPending}
          disabled={mismatch}
          onUse={(p) => pickExisting.mutate(p)}
          onCreateNew={() => setChosenNew(true)}
        />
      ) : null}

      {draft.kind === "party_create" ? <PartyDraftPreview draft={draft} /> : null}
      {draft.kind === "lot_intake" || draft.kind === "lot_arrival" ? <LotDraftPreview draft={draft} /> : null}
      {draft.kind === "opening_balance" ? <OpeningDraftPreview draft={draft} /> : null}
      {!KNOWN_PREVIEW_KINDS.has(draft.kind) && !hasDraftExtension(draft.kind) ? <GenericPreviewFields draft={draft} /> : null}
      {hasDraftExtension(draft.kind) ? (
        <DraftExtension draft={draft} busy={patch.isPending} disabled={mismatch || expired} onPatch={(c) => patch.mutate(c)} />
      ) : null}

      <EffectsList effects={draft.preview.effects ?? []} />
      <WarningsList warnings={draft.preview.warnings ?? []} />

      {open && missing.length > 0 && !needsChoice && !hasDraftExtension(draft.kind) ? (
        <MissingFields draft={draft} busy={patch.isPending} disabled={mismatch || expired} onPatch={(c) => patch.mutate(c)} />
      ) : null}

      {draft.kind !== "party_create" ? <JournalTable lines={draft.preview.journal_lines ?? []} /> : null}

      {open ? (
        <Card labelledBy="confirm-title" className="border-2 border-stone-300">
          <h2 id="confirm-title" className="sr-only">
            Confirm or cancel
          </h2>
          {expired ? (
            <div className="flex flex-col gap-3">
              <p className="text-stone-800">This preview expired. Nothing was saved. Refresh it to check the numbers again.</p>
              <Button onClick={() => patch.mutate({})} loading={patch.isPending} loadingText="Refreshing…" disabled={mismatch} block>
                Refresh preview
              </Button>
            </div>
          ) : (
            <p className="mb-3 text-sm text-stone-700" data-testid="draft-expiry">
              Nothing is saved until you confirm. This preview is valid until {formatTime(draft.expires_at)}
              {minutesLeft >= 0 ? ` (about ${Math.max(1, minutesLeft)} min left)` : ""}.
            </p>
          )}
          {!expired ? (
            <Button
              block
              className="min-h-14 text-lg"
              onClick={() => confirm.mutate(draft)}
              disabled={!canConfirm}
              loading={confirm.isPending}
              loadingText="Saving…"
              aria-describedby={!canConfirm ? "confirm-blocked-reason" : undefined}
            >
              Confirm and save
            </Button>
          ) : null}
          {!canConfirm && !expired ? (
            <p id="confirm-blocked-reason" className="mt-2 text-sm font-semibold text-stone-800">
              {mismatch
                ? `Switch back to ${draftBusiness} to confirm.`
                : needsChoice
                  ? "First choose an existing person or create a new one."
                  : missing.includes("whatsapp_not_configured")
                    ? "Sending on WhatsApp isn't available right now, so this cannot be confirmed."
                    : missing.length > 0
                      ? "Add the missing details above first."
                    : "This draft cannot be confirmed yet."}
            </p>
          ) : null}
          <Button variant="danger" block className="mt-3" onClick={() => cancel.mutate()} loading={cancel.isPending} loadingText="Cancelling…">
            Cancel draft
          </Button>
        </Card>
      ) : null}

      {draft.status === "cancelled" || draft.status === "expired" || draft.status === "superseded" ? (
        <Link to={ws.path()} className="inline-flex min-h-11 items-center font-semibold text-brand-900 underline underline-offset-4">
          Back to home
        </Link>
      ) : null}
    </div>
  );
}

function CandidateChooser({
  candidates,
  busy,
  disabled,
  onUse,
  onCreateNew,
}: {
  candidates: Party[];
  busy: boolean;
  disabled: boolean;
  onUse: (p: Party) => void;
  onCreateNew: () => void;
}) {
  return (
    <Card className="border-2 border-amber-500" labelledBy="candidates-title">
      <h2 id="candidates-title" className="text-xl font-bold" data-testid="candidates-title">
        Is this one of these people?
      </h2>
      <p className="mt-1 text-stone-700">Someone with the same name or phone is already recorded. Check the village, phone and reference.</p>
      <ul className="mt-3 flex flex-col gap-3">
        {candidates.map((c) => (
          <li key={c.id} className="flex flex-col gap-2 rounded-xl border border-stone-300 p-3 sm:flex-row sm:items-center sm:justify-between" data-testid="candidate">
            <PartyIdentity party={c} compact />
            <Button variant="secondary" onClick={() => onUse(c)} disabled={busy || disabled} className="shrink-0" aria-label={`Use existing ${c.display_name} ${c.short_ref}`}>
              Use existing
            </Button>
          </li>
        ))}
      </ul>
      <Button block className="mt-4" onClick={onCreateNew} disabled={busy || disabled}>
        No — create a new person
      </Button>
    </Card>
  );
}

const MONEY_FIELDS = new Set(["transport_paise", "labour_flat_paise", "amount_paise", "advance_context.amount_paise"]);
const POSITIVE_MONEY = new Set(["amount_paise", "advance_context.amount_paise"]);
const TEXT_FIELDS = new Set(["locality", "description", "quantity", "crop", "source_note"]);

function MissingFields({ draft, busy, disabled, onPatch }: { draft: Draft; busy: boolean; disabled: boolean; onPatch: (changes: Record<string, unknown>) => void }) {
  const missing = draft.preview.missing_fields;
  const editable = missing.filter((f) => MONEY_FIELDS.has(f) || TEXT_FIELDS.has(f));
  const other = missing.filter((f) => !editable.includes(f));
  const showDescription = draft.kind === "party_create" && missing.includes("locality") && !missing.includes("description");
  const [values, setValues] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});

  function submit(e: FormEvent) {
    e.preventDefault();
    const changes: Record<string, unknown> = {};
    const errs: Record<string, string> = {};
    for (const field of editable) {
      const raw = (values[field] ?? "").trim();
      if (MONEY_FIELDS.has(field)) {
        const r = rupeesToPaise(raw, { allowZero: !POSITIVE_MONEY.has(field) });
        if (!r.ok) errs[field] = r.error;
        else if (field === "advance_context.amount_paise") changes["advance_context"] = { kind: "new_cash", amount_paise: r.paise };
        else changes[field] = r.paise;
      } else if (raw) changes[field] = raw;
      else if (!(field === "locality" && showDescription && (values["description"] ?? "").trim())) errs[field] = `Enter the ${fieldLabel(field).toLowerCase()}.`;
    }
    if (showDescription && (values["description"] ?? "").trim()) changes["description"] = (values["description"] ?? "").trim();
    setErrors(errs);
    if (Object.keys(errs).length === 0) onPatch(changes);
  }

  return (
    <Card className="border-2 border-amber-500" labelledBy="missing-title">
      <h2 id="missing-title" className="text-lg font-bold">
        A few details are missing
      </h2>
      <ul className="mt-1 list-disc pl-5" data-testid="missing-fields">
        {missing.map((f) => (
          <li key={f}>{fieldLabel(f)}</li>
        ))}
      </ul>
      {draft.kind === "party_create" && missing.includes("locality") ? (
        <p className="mt-2 text-stone-700">Add a village/locality or a short description so this person can be told apart from others with the same name.</p>
      ) : null}
      {editable.length > 0 ? (
        <form onSubmit={submit} noValidate className="mt-3 flex flex-col gap-3">
          {editable.map((f) => (
            <TextField
              key={f}
              id={`missing-${f.replace(/\./g, "-")}`}
              label={fieldLabel(f)}
              prefix={MONEY_FIELDS.has(f) ? "₹" : undefined}
              inputMode={MONEY_FIELDS.has(f) || f === "quantity" ? "decimal" : undefined}
              hint={MONEY_FIELDS.has(f) && !POSITIVE_MONEY.has(f) ? "Enter 0 if there is no charge." : undefined}
              value={values[f] ?? ""}
              onChange={(e) => setValues((v) => ({ ...v, [f]: e.target.value }))}
              error={errors[f]}
            />
          ))}
          {showDescription ? (
            <TextField
              id="missing-description"
              label="Or a distinguishing description"
              optional
              value={values["description"] ?? ""}
              onChange={(e) => setValues((v) => ({ ...v, description: e.target.value }))}
            />
          ) : null}
          <Button type="submit" variant="secondary" loading={busy} loadingText="Updating…" disabled={disabled}>
            Update preview
          </Button>
        </form>
      ) : null}
      {other.length > 0 ? (
        <p className="mt-3 text-stone-700">These details cannot be added here. Cancel this draft and start again with them.</p>
      ) : null}
    </Card>
  );
}
