import { useQuery } from "@tanstack/react-query";
import { isTerminalJob, voiceApi, type JobStatus } from "../../api/voice";
import { useWorkspace } from "../../state/workspace";

export type StepState = "done" | "active" | "todo" | "failed";

export const FAILED = new Set(["failed", "rejected", "too_long"]);
export const CLARIFY = new Set(["clarification"]);

const STAGE_INDEX: Record<string, number> = { received: 1, media_ready: 1, transcribed: 2, interpreted: 2, drafted: 3, clarification: 3, answered: 3, recorded: 3 };

export function timelineSteps(job: JobStatus | undefined, hasAudio: boolean): { label: string; state: StepState }[] {
  const state = job?.state ?? "received";
  const failed = FAILED.has(state) || job?.stage === "rejected" || job?.stage === "failed";
  const reached = STAGE_INDEX[job?.stage ?? "received"] ?? 1;
  const current = hasAudio ? reached : Math.max(reached, 2);
  const finalLabel = failed
    ? state === "too_long"
      ? "Too long: record a shorter note"
      : state === "rejected" || job?.stage === "rejected"
        ? "Not accepted"
      : "Could not finish"
    : CLARIFY.has(state)
      ? "Needs your answer"
      : state === "answered" || job?.stage === "answered"
        ? "Answered"
        : (job?.recorded?.length ?? 0) > 0
          ? "Recorded"
        : state === "awaiting_confirmation"
          ? (job?.drafts?.length ?? job?.draft_ids?.length ?? 0) > 1
            ? "Drafts ready to check"
            : "Draft ready to check"
        : "Draft";
  const steps = [
    { label: "Received", key: 0 },
    ...(hasAudio ? [{ label: "Turning speech into text", key: 1 }] : []),
    { label: "Understanding", key: 2 },
    { label: finalLabel, key: 3 },
  ];
  const done = isTerminalJob(state, job?.stage) && !failed;
  return steps.map((s) => {
    let st: StepState;
    if (s.key === 0 || done || s.key < current) st = "done";
    else if (s.key === current) st = failed ? "failed" : "active";
    else st = failed && s.key === 3 ? "failed" : "todo";
    return { label: s.label, state: st };
  });
}

export function useJob(jobId: string) {
  const ws = useWorkspace();
  return useQuery({
    queryKey: ["workspace", ws.workspaceId, "job", jobId],
    queryFn: () => voiceApi.job(ws.workspaceId, jobId),
    // Parked items are recorded in the background after their party (D41): keep polling a while until they land.
    refetchInterval: (q) => {
      const d = q.state.data;
      if (!isTerminalJob(d?.state, d?.stage)) return 1500;
      return (d?.parked?.length ?? 0) > 0 && q.state.dataUpdateCount < 60 ? 3000 : false;
    },
    refetchOnWindowFocus: false,
  });
}
