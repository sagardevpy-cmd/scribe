import { useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router";
import { api, queryKeys } from "../../api/endpoints";
import { candidateDescription, candidateLabel, transcriptText, type CandidateBrief } from "../../api/voice";
import { Alert, Button, Card, TextField } from "../../components/ui";
import { useWorkspace } from "../../state/workspace";
import { CLARIFY, FAILED, timelineSteps, useJob, type StepState } from "./jobState";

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
  const draftIds = data?.draft_ids ?? [];
  const state = data?.state ?? "received";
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
      <p className="mt-2 text-sm text-stone-700">Received is not saved. Only a confirmed draft with a receipt is saved.</p>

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

      {FAILED.has(state) || data?.stage === "rejected" || data?.stage === "failed" ? (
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
          question={data.clarification.question}
          candidates={Object.values(data.clarification.candidates ?? {}).flat()}
          busy={answering}
          onAnswer={(text) => onAnswer({ text, draftId: data.clarification?.draft_id ?? draftIds[0] ?? null })}
        />
      ) : null}

      {draftIds.length > 0 ? (
        <ul className="mt-3 flex flex-col gap-2">
          {draftIds.map((id) => (
            <li key={id}>
              <DraftSummaryCard draftId={id} />
            </li>
          ))}
        </ul>
      ) : null}
    </Card>
  );
}

function ClarificationBox({
  question,
  candidates,
  busy,
  onAnswer,
}: {
  question: string;
  candidates: CandidateBrief[];
  busy: boolean;
  onAnswer: (text: string) => void;
}) {
  const [text, setText] = useState("");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (text.trim()) onAnswer(text.trim());
  };
  return (
    <div className="mt-3 rounded-xl border-2 border-amber-500 bg-amber-50 p-3" data-testid="clarification">
      <p className="text-lg font-bold text-amber-950">{question}</p>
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

function DraftSummaryCard({ draftId }: { draftId: string }) {
  const ws = useWorkspace();
  const draft = useQuery({
    queryKey: queryKeys.draft(draftId),
    queryFn: () => api.draft(ws.workspaceId, draftId),
  });
  const d = draft.data;
  const saved = d?.status === "committed";
  return (
    <div className={`rounded-xl border-2 p-3 ${saved ? "border-brand-700 bg-brand-50" : "border-amber-500 bg-white"}`} data-testid="job-draft">
      <p className="text-sm font-bold">{saved ? `Saved · receipt ${d?.receipt?.short_ref ?? ""}` : d ? "Draft · not saved yet" : "Loading draft…"}</p>
      {d?.preview.summary ? <p className="mt-1 text-lg font-semibold">{d.preview.summary}</p> : null}
      {d && d.preview.missing_fields?.length ? (
        <p className="mt-1 text-sm text-stone-800">Missing: {d.preview.missing_fields.join(", ").replace(/_/g, " ")}</p>
      ) : null}
      <Link
        to={ws.path(`drafts/${draftId}`)}
        className="mt-2 inline-flex min-h-12 items-center justify-center rounded-xl bg-brand-800 px-4 font-semibold text-white hover:bg-brand-900"
      >
        {saved ? "Open receipt" : "Review and confirm"}
      </Link>
    </div>
  );
}
