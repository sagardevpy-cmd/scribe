import { ApiError, apiRequest, parseErrorBody, readCookie } from "./client";
import type { Timestamp, UUID } from "./types";

export type JobState =
  | "received"
  | "processing"
  | "retry_scheduled"
  | "awaiting_confirmation"
  | "clarification"
  | "answered"
  | "too_long"
  | "rejected"
  | "failed"
  | (string & {});

export type JobStage = "received" | "media_ready" | "transcribed" | "interpreted" | "drafted" | "clarification" | "answered" | "rejected" | (string & {});

export interface IntakeAck {
  source_id: UUID;
  job_id: UUID;
  conversation_id: UUID;
  state: JobState;
}

export interface CandidateBrief {
  ref: string;
  name?: string | null;
  original_script_name?: string | null;
  locality?: string | null;
  roles?: string[];
  farmer?: string | null;
  farmer_ref?: string | null;
  crop?: string | null;
  unit?: string | null;
  available_quantity?: string | null;
}

export interface DraftCandidate {
  ref: UUID;
  kind: string;
  status: string;
  summary?: string | null;
  payload?: Record<string, unknown>;
}

export interface Clarification {
  question: string;
  missing_fields?: string[];
  /** Party/lot candidates keyed by field; "draft" and "duplicate_of" carry different shapes. */
  candidates?: Record<string, unknown[]>;
  reason?: string | null;
  draft_id?: UUID | null;
  /** Fixed reply texts the server understands, e.g. ["haan, ek aur", "nahin"]. */
  choices?: string[];
}

export interface JobStatus {
  job_id: UUID;
  source_id: UUID;
  conversation_id: UUID;
  kind: "audio" | "text" | (string & {});
  channel?: string;
  stage: JobStage;
  state: JobState;
  attempts?: number;
  next_attempt_at?: Timestamp | null;
  duration_ms?: number | null;
  transcript?: { text: string; language_code?: string | null; provider?: string | null; model?: string | null } | null;
  clarification?: Clarification | null;
  error?: { code: string; message: string } | null;
  draft_ids?: UUID[];
  /** Server-generated assistant text (never raw model output). */
  reply?: string | null;
  /** D40: every draft a note produced (ids also appear in draft_ids). */
  drafts?: { id: UUID; kind?: string; status?: string; revision?: number; summary?: string | null; reason?: string | null; missing_fields?: string[] }[];
  /** Items waiting on another draft, e.g. a sale parked until a new buyer is confirmed. */
  parked?: { summary?: string | null; kind?: string; waiting_for?: string | null; waiting_for_draft_id?: UUID | null }[];
  /* documents: serial/type/revision/language; download goes through the documents API (no URL in the job). */
  /** D41: entries the server recorded automatically from this note (receipts, not drafts). */
  recorded?: RecordedItem[];
  /** Statements issued by this note. */
  documents?: { id: UUID; serial?: string; type?: string; revision?: number; language?: string; label?: string | null }[];
  received_at?: Timestamp;
  updated_at?: Timestamp;
}

export interface RecordedItem {
  draft_id: UUID;
  kind: string;
  receipt_ref?: string | null;
  summary?: string | null;
  party?: string | null;
  crop?: string | null;
  quantity?: string | null;
  unit?: string | null;
  rate?: string | null;
  amount_paise?: string | null;
  payment_mode?: string | null;
  undone?: boolean;
}

export interface UndoResult {
  receipt: { id: UUID; short_ref: string; draft_id: UUID; kind: string };
  undone: { draft_id: UUID; receipt_id: UUID; receipt_ref: string; kind: string; business_event_id: UUID };
  replayed: boolean;
}

/** D41 Undo: posts a reversing correction for a recorded entry; the original stays in the history. */
export async function undoReceipt(workspaceId: string, draftId: string, idempotencyKey: string): Promise<UndoResult> {
  const headers: Record<string, string> = { Accept: "application/json", "Idempotency-Key": idempotencyKey };
  const token = await csrfToken();
  if (token) headers["X-CSRF-Token"] = token;
  let response: Response;
  try {
    response = await fetch(`/api/workspaces/${encodeURIComponent(workspaceId)}/receipts/${encodeURIComponent(draftId)}/undo`, {
      method: "POST",
      headers,
      credentials: "include",
    });
  } catch {
    throw new ApiError(0, "network_error", "Could not reach TradeScribe. Press Undo again; it will not undo twice.");
  }
  const text = await response.text();
  let body: unknown;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = null;
  }
  if (!response.ok) throw parseErrorBody(response.status, body);
  return body as UndoResult;
}

export interface SendTextRequest {
  text: string;
  client_request_id: string;
  reply_to_draft_id?: string;
}

export interface ConversationEvent {
  id: string;
  seq: string;
  kind: string;
  source_id: UUID | null;
  body: Record<string, unknown> | null;
  created_at: Timestamp;
}

const TERMINAL_STATES: ReadonlySet<string> = new Set(["awaiting_confirmation", "clarification", "answered", "recorded", "too_long", "rejected", "failed"]);
const TERMINAL_STAGES: ReadonlySet<string> = new Set(["drafted", "clarification", "answered", "recorded", "rejected", "failed"]);

export function isTerminalJob(state: JobState | undefined, stage?: JobStage): boolean {
  return (state !== undefined && TERMINAL_STATES.has(state)) || (stage !== undefined && TERMINAL_STAGES.has(stage));
}

export interface VoiceSample {
  sample_id: string;
  text: string;
  description: string;
  label: string;
}

async function csrfToken(): Promise<string | null> {
  const existing = readCookie("ts_csrf");
  if (existing) return existing;
  try {
    await fetch("/api/config", { credentials: "include", headers: { Accept: "application/json" } });
  } catch {
    return null;
  }
  return readCookie("ts_csrf");
}

export async function uploadAudio(
  workspaceId: string,
  blob: Blob,
  clientRequestId: string,
  options: { replyToDraftId?: string | null; signal?: AbortSignal } = {},
): Promise<IntakeAck> {
  const form = new FormData();
  const ext = blob.type.includes("ogg") ? "ogg" : blob.type.includes("mp4") ? "m4a" : "webm";
  form.append("file", blob, `note.${ext}`);
  form.append("client_request_id", clientRequestId);
  if (options.replyToDraftId) form.append("reply_to_draft_id", options.replyToDraftId);
  const headers: Record<string, string> = { Accept: "application/json", "X-Workspace-Id": workspaceId };
  const token = await csrfToken();
  if (token) headers["X-CSRF-Token"] = token;
  let response: Response;
  try {
    response = await fetch("/api/messages/audio", { method: "POST", body: form, headers, credentials: "include", signal: options.signal });
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === "AbortError") throw cause;
    throw new ApiError(0, "network_error", "Could not reach TradeScribe. Your recording is kept on this screen; try sending again.");
  }
  const text = await response.text();
  let body: unknown;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = null;
  }
  if (!response.ok) throw parseErrorBody(response.status, body);
  return body as IntakeAck;
}

export const voiceApi = {
  sendText: (workspaceId: string, body: SendTextRequest) =>
    apiRequest<IntakeAck>("/api/messages/text", { method: "POST", body, workspaceId }),
  samples: (workspaceId: string) => apiRequest<{ items: VoiceSample[] }>("/api/messages/samples", { workspaceId }),
  sendSample: (workspaceId: string, body: { client_request_id: string; sample_id: string }) =>
    apiRequest<IntakeAck>("/api/messages/sample", { method: "POST", body, workspaceId }),
  currentConversation: (workspaceId: string) => apiRequest<{ conversation_id: string | null }>("/api/conversations/current", { workspaceId }),
  job: (workspaceId: string, id: string) => apiRequest<JobStatus>(`/api/jobs/${encodeURIComponent(id)}`, { workspaceId }),
  events: (workspaceId: string, conversationId: string, cursor?: string) =>
    apiRequest<{ items: ConversationEvent[]; next_cursor: string }>(
      `/api/conversations/${encodeURIComponent(conversationId)}/events${cursor ? `?cursor=${encodeURIComponent(cursor)}` : ""}`,
      { workspaceId },
    ),
};

export function transcriptText(job: JobStatus | undefined): string | null {
  return job?.transcript?.text || null;
}

export function candidateLabel(c: CandidateBrief): string {
  if (c.crop) return `${c.crop} ${c.ref} · ${c.farmer ?? ""}${c.farmer_ref ? ` (${c.farmer_ref})` : ""}`;
  return `${c.name ?? ""} ${c.ref}`.trim();
}

export function candidateDescription(c: CandidateBrief): string | null {
  if (c.crop) return c.available_quantity ? `${c.available_quantity} ${c.unit ?? ""} available` : null;
  return [c.original_script_name, c.locality].filter(Boolean).join(" · ") || null;
}
