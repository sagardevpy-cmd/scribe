import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { candidateDescription, candidateLabel, isTerminalJob, transcriptText, type CandidateBrief, type Clarification, type DraftCandidate } from "../../api/voice";
import { Alert, Button, Card, TextField } from "../../components/ui";
import { DocumentDownload } from "../statements/DocumentDownload";
import { useWorkspace } from "../../state/workspace";
import { DraftActionCard } from "./DraftActionCard";
import { RecordedTable } from "./RecordedTable";
import { CLARIFY, FAILED, timelineSteps, useJob, type StepState } from "./jobState";

/** Model-written replies (D42) may be Hindi in Devanagari; mark them so screen readers and fonts pick Hindi. */
const DEVANAGARI = /[\u0900-\u097F]/;

function StepIcon({ state }: { state: StepState }) {
  if (state === "done") return <span className="flex size-6 items-center justify-center rounded-full bg-brand-800 text-sm font-bold text-white" aria-hidden="true">✓</span>;
  if (state === "failed") return <span className="flex size-6 items-center justify-center rounded-full bg-red-700 text-sm font-bold text-white" aria-hidden="true">!</span>;
  if (state === "active")
    return <span className="inline-block size-6 animate-spin rounded-full border-3 border-brand-800 border-t-transparent" aria-hidden="true" />;
  return <span className="block size-6 rounded-full border-2 border-stone-400" aria-hidden="true" />;
}

const STEP_SR: Record<StepState, string> = { done: "done", active: "in progress", todo: "waiting", failed: "failed" };

interface JobCardProps {
  jobId: string;
  hasAudio: boolean;
  label: string;
  onAnswer: (args: { text: string; draftId: string | null }) => void;
  answering: boolean;
}

export function JobCard({ jobId, hasAudio, label, onAnswer, answering }: JobCardProps) {
  const job = useJob(jobId);
  const data = job.data;
  const steps = timelineSteps(data, hasAudio);
  const transcript = transcriptText(data);
  const recorded = data?.recorded ?? [];
  const recordedIds = new Set(recorded.map((r) => r.draft_id));
  // D41: recorded entries go in the table; only still-open drafts (questions, an owner merge) get cards.
  const draftIds = Array.from(new Set([...(data?.draft_ids ?? []), ...(data?.drafts ?? []).map((d) => d.id)])).filter((id) => !recordedIds.has(id));
  const parked = data?.parked ?? [];
  // After a confirm, waiting drafts (e.g. an arrival for a just-confirmed farmer) appear on the job: refetch a few times.
  const refreshAfterDecision = () => {
    void job.refetch();
    for (const ms of [1500, 4000, 8000]) window.setTimeout(() => void job.refetch(), ms);
  };
  const documents = data?.documents ?? [];
  const state = data?.state ?? "received";
  const failed = FAILED.has(state) || data?.stage === "rejected" || data?.stage === "failed";
  const queryClient = useQueryClient();
  const terminalNow = isTerminalJob(data?.state, data?.stage);
  const ws = useWorkspace();
  const recordedCount = data?.recorded?.length ?? 0;
  useEffect(() => {
    if (terminalNow) void queryClient.invalidateQueries({ queryKey: ["draft"] });
  }, [terminalNow, queryClient]);
  useEffect(() => {
    if (recordedCount > 0) {
      void queryClient.invalidateQueries({ queryKey: ["workspace", ws.workspaceId] });
      void queryClient.invalidateQueries({ queryKey: ["views", ws.workspaceId] });
    }
  }, [recordedCount, queryClient, ws.workspaceId]);
  const current = steps.find((s) => s.state === "active" || s.state === "failed") ?? steps[steps.length - 1];

  return (
    <Card labelledBy={`job-${jobId}-title`} className="border-2 border-stone-300">
      <h3 id={`job-${jobId}-title`} className="text-lg font-bold">
        {label}
      </h3>
      <p className="sr-only" aria-live="polite" data-testid="job-status-live">
        {current ? `${current.label}: ${STEP_SR[current.state]}` : ""}
      </p>
      <ol className="mt-2 flex flex-col gap-2" data-testid="job-timeline" aria-label="Progress">
        {steps.map((s) => (
          <li key={s.label} className="flex items-center gap-3" data-state={s.state}>
            <StepIcon state={s.state} />
            <span className={s.state === "todo" ? "text-stone-600" : "font-semibold"}>
              {s.label}
              <span className="sr-only"> ({STEP_SR[s.state]})</span>
            </span>
          </li>
        ))}
      </ol>
      <p className="mt-2 text-sm text-stone-700">Complete entries are recorded automatically; if anything is missing you will be asked.</p>

      {job.isError ? (
        <div className="mt-3">
          <Alert tone="error" title="Could not check progress">
            {job.error.message}
          </Alert>
          <Button variant="secondary" className="mt-2" onClick={() => void job.refetch()}>
            Check again
          </Button>
        </div>
      ) : null}

      {transcript ? (
        <div className="mt-3 rounded-xl bg-stone-100 p-3" data-testid="job-transcript">
          <p className="text-sm font-semibold text-stone-700">{hasAudio ? "We heard" : "You wrote"}</p>
          <p className="text-lg break-words">“{transcript}”</p>
        </div>
      ) : null}

      {data?.reply && !failed && data.reply.trim() !== (data.clarification?.question ?? "").trim() ? (
        <div className="mt-3 rounded-xl border border-stone-300 bg-white p-3" data-testid="job-reply">
          <p className="text-sm font-semibold text-stone-700">TradeScribe</p>
          <p className="text-base leading-relaxed break-words whitespace-pre-line" lang={DEVANAGARI.test(data.reply) ? "hi" : undefined}>
            {data.reply}
          </p>
        </div>
      ) : null}

      {failed ? (
        <div className="mt-3">
          <Alert tone="error" title="This note could not be processed">
            {(state === "too_long" ? data?.clarification?.question : null) ?? data?.error?.message ?? "Nothing was saved. Record again, or type the sale below."}
          </Alert>
        </div>
      ) : null}

      {state === "retry_scheduled" ? (
        <div className="mt-3">
          <Alert tone="warning" title="Taking longer than usual">
            {data?.error?.message ? `${data.error.message} ` : ""}We will try again automatically; nothing has been saved yet.
          </Alert>
        </div>
      ) : null}

      {data?.clarification && CLARIFY.has(state) ? (
        <ClarificationBox
          clarification={data.clarification}
          originalText={transcript}
          busy={answering}
          onAnswer={(text, draftId) => onAnswer({ text, draftId: draftId !== undefined ? draftId : (data.clarification?.draft_id ?? draftIds[0] ?? null) })}
        />
      ) : null}

      {parked.length > 0 ? (
        <ul className="mt-3 flex flex-col gap-2" data-testid="job-parked">
          {parked.map((p, i) => (
            <li key={i} className="rounded-xl border-2 border-dashed border-stone-400 bg-stone-50 p-3">
              <p className="text-sm font-bold text-stone-700">Waiting · not created yet</p>
              <p className="font-semibold break-words">{p.summary ?? p.kind?.replace(/_/g, " ") ?? "Next step"}</p>
              {p.waiting_for || !p.summary ? (
                <p className="text-sm text-stone-700">Will be created after you confirm {p.waiting_for ?? "the new person above"}.</p>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}

      {documents.length > 0 ? (
        <ul className="mt-3 flex flex-col gap-2" data-testid="job-documents">
          {documents.map((doc) => (
            <li key={doc.id} className="rounded-xl border-2 border-brand-700 bg-white p-3">
              <p className="font-semibold">
                {doc.label ?? doc.type?.replace(/_/g, " ") ?? "Statement"} {doc.serial ?? ""}
                {doc.revision ? ` · version ${doc.revision}` : ""}
              </p>
              <DocumentDownload documentId={doc.id} language={doc.language} serial={doc.serial} />
            </li>
          ))}
        </ul>
      ) : null}

      <RecordedTable items={recorded} />

      {draftIds.length > 0 ? (
        <ul className="mt-3 flex flex-col gap-2">
          {draftIds.map((id) => (
            <li key={id}>
              <DraftActionCard draftId={id} onSettled={refreshAfterDecision} />
            </li>
          ))}
        </ul>
      ) : null}
    </Card>
  );
}

function ClarificationBox({
  clarification,
  originalText,
  busy,
  onAnswer,
}: {
  clarification: Clarification;
  originalText: string | null;
  busy: boolean;
  onAnswer: (text: string, draftId?: string | null) => void;
}) {
  const question = clarification.question;
  const missing = clarification.missing_fields ?? [];
  const raw = clarification.candidates ?? {};
  const candidates = Object.entries(raw)
    .filter(([k]) => k !== "draft" && k !== "duplicate_of" && k !== "transport_lots")
    .flatMap(([, v]) => v as CandidateBrief[]);
  const draftChoices = missing.includes("draft") ? ((raw["draft"] ?? []) as DraftCandidate[]) : [];
  const fixedChoices = clarification.choices ?? [];
  const transportLots = (raw["transport_lots"] ?? []) as { ref?: string | null; farmer?: string | null; parked?: boolean }[];
  const newBuyerFirst = missing.includes("confirm_new_buyer");
  const [text, setText] = useState("");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (text.trim()) onAnswer(text.trim());
  };
  return (
    <div className="mt-3 rounded-xl border-2 border-amber-500 bg-amber-50 p-4" data-testid="clarification" role="group" aria-label="Question from the assistant">
      <p className="text-sm font-bold tracking-wide text-amber-900 uppercase">Needs your answer</p>
      <p className="mt-1 text-xl font-bold break-words whitespace-pre-line text-amber-950" data-testid="clarification-question" lang={/[\u0900-\u097F]/.test(question) ? "hi" : undefined}>
        {question}
      </p>
      <button
        type="button"
        onClick={() => {
          const mic = document.querySelector<HTMLButtonElement>('[data-testid="record-toggle"]');
          mic?.scrollIntoView({ block: "center" });
          mic?.focus();
        }}
        className="mt-3 inline-flex min-h-12 items-center gap-2 rounded-xl bg-brand-800 px-4 font-semibold text-white hover:bg-brand-900"
        data-testid="answer-with-mic"
      >
        Answer with the mic
      </button>
      {newBuyerFirst ? (
        <p className="mt-2 rounded-lg bg-white px-3 py-2 font-semibold" data-testid="confirm-new-buyer">
          Confirm the new buyer first (below). The sale will then be drafted automatically; nothing is saved until you confirm it.
        </p>
      ) : null}
      {transportLots.length > 0 ? (
        <ul className="mt-2 flex flex-wrap gap-2" aria-label="Lots waiting for a transport charge" data-testid="transport-lots">
          {transportLots.map((l, i) => (
            <li key={l.ref ?? i} className="rounded-full border border-amber-600 bg-white px-3 py-1 text-sm font-semibold">
              {l.farmer ?? "Lot"}
              {l.parked ? " (waiting)" : ""}
            </li>
          ))}
        </ul>
      ) : null}
      {draftChoices.length > 0 ? (
        <ul className="mt-2 flex flex-col gap-2" aria-label="Which draft">
          {draftChoices.map((d) => (
            <li key={d.ref}>
              <button
                type="button"
                disabled={busy || !originalText}
                onClick={() => originalText && onAnswer(originalText, d.ref)}
                className="flex min-h-12 w-full flex-col items-start rounded-xl border-2 border-stone-300 bg-white px-3 py-2 text-left hover:border-brand-800 disabled:opacity-60"
                data-testid="clarification-draft-choice"
              >
                <span className="font-semibold">{d.summary ?? d.kind.replace(/_/g, " ")}</span>
                <span className="text-sm text-stone-700">Apply the change to this draft · {d.status.replace(/_/g, " ")}</span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      {fixedChoices.length > 0 ? (
        <div className="mt-2 flex flex-col gap-2 sm:flex-row" data-testid="clarification-fixed-choices">
          {fixedChoices.map((c) => (
            <Button key={c} variant="secondary" disabled={busy} onClick={() => onAnswer(c, null)}>
              {c}
            </Button>
          ))}
        </div>
      ) : null}
      {candidates.length > 0 ? (
        <ul className="mt-2 flex flex-col gap-2" aria-label="Choices">
          {candidates.map((c) => (
            <li key={c.ref}>
              <button
                type="button"
                disabled={busy}
                onClick={() => onAnswer(candidateLabel(c))}
                className="flex min-h-12 w-full flex-col items-start rounded-xl border-2 border-stone-300 bg-white px-3 py-2 text-left hover:border-brand-800 disabled:opacity-60"
                data-testid="clarification-choice"
              >
                <span className="font-semibold">{candidateLabel(c)}</span>
                {candidateDescription(c) ? <span className="text-sm text-stone-700">{candidateDescription(c)}</span> : null}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      <form onSubmit={submit} className="mt-3 flex flex-col gap-2 sm:flex-row sm:items-end">
        <div className="flex-1">
          <TextField label="Your answer" value={text} onChange={(e) => setText(e.target.value)} autoComplete="off" />
        </div>
        <Button type="submit" variant="secondary" loading={busy} loadingText="Sending…" disabled={!text.trim()}>
          Send answer
        </Button>
      </form>
    </div>
  );
}
