import { ApiError } from "../../api/client";
import { api } from "../../api/endpoints";
import { uploadAudio, voiceApi } from "../../api/voice";
import { randomId } from "../../lib/idempotency";
import { getItem, setItem } from "../../lib/storage";

export type QueueState =
  | "queued"
  | "uploading"
  | "received"
  | "processing"
  | "clarification"
  | "awaiting_confirmation"
  | "saved"
  | "failed";

export interface QueuedRecording {
  id: string;
  clientRequestId: string;
  scope: string;
  userId: string;
  workspaceId: string;
  blob: Blob;
  mimeType: string;
  durationMs: number | null;
  createdAt: string;
  updatedAt: string;
  state: QueueState;
  attempts: number;
  lastError: string | null;
  sourceId: string | null;
  jobId: string | null;
  conversationId: string | null;
  draftId: string | null;
}

export interface RecordingMeta {
  userId: string;
  workspaceId: string;
  clientRequestId?: string;
  mimeType?: string;
  durationMs?: number | null;
}

export interface QueueBackend {
  put(rec: QueuedRecording): Promise<void>;
  get(id: string): Promise<QueuedRecording | undefined>;
  list(): Promise<QueuedRecording[]>;
  delete(id: string): Promise<void>;
}

export class QueueUnavailableError extends Error {
  constructor(message = "This browser cannot keep recordings while offline. Keep this page open until the upload finishes.") {
    super(message);
    this.name = "QueueUnavailableError";
  }
}

const DB_NAME = "tradescribe-offline";
const STORE = "recordings";

function reqToPromise<T>(req: IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error ?? new Error("IndexedDB request failed"));
  });
}

export function indexedDbBackend(): QueueBackend | null {
  let factory: IDBFactory | undefined;
  try {
    factory = globalThis.indexedDB;
  } catch {
    return null;
  }
  if (!factory) return null;
  let dbPromise: Promise<IDBDatabase> | null = null;
  const open = () => {
    dbPromise ??= new Promise<IDBDatabase>((resolve, reject) => {
      const req = factory.open(DB_NAME, 1);
      req.onupgradeneeded = () => {
        if (!req.result.objectStoreNames.contains(STORE)) req.result.createObjectStore(STORE, { keyPath: "id" });
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => {
        dbPromise = null;
        reject(req.error ?? new Error("Could not open IndexedDB"));
      };
    });
    return dbPromise;
  };
  const tx = async <T>(mode: IDBTransactionMode, fn: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> => {
    const db = await open();
    return reqToPromise(fn(db.transaction(STORE, mode).objectStore(STORE)));
  };
  return {
    put: async (rec) => {
      await tx("readwrite", (s) => s.put(rec));
    },
    get: (id) => tx("readonly", (s) => s.get(id) as IDBRequest<QueuedRecording | undefined>),
    list: () => tx("readonly", (s) => s.getAll() as IDBRequest<QueuedRecording[]>),
    delete: async (id) => {
      await tx("readwrite", (s) => s.delete(id));
    },
  };
}

export function memoryBackend(): QueueBackend {
  const items = new Map<string, QueuedRecording>();
  return {
    put: (rec) => {
      items.set(rec.id, { ...rec });
      return Promise.resolve();
    },
    get: (id) => Promise.resolve(items.has(id) ? { ...items.get(id)! } : undefined),
    list: () => Promise.resolve([...items.values()].map((r) => ({ ...r }))),
    delete: (id) => {
      items.delete(id);
      return Promise.resolve();
    },
  };
}

export type UploadResult =
  | { ok: true; sourceId: string; jobId: string | null; conversationId: string | null; state: string }
  | { ok: false; kind: "network" | "auth" | "forbidden" | "conflict" | "rejected" | "server"; message: string };

export type Uploader = (rec: QueuedRecording) => Promise<UploadResult>;
export type StatusFetcher = (rec: QueuedRecording) => Promise<{ state: QueueState; draftId?: string | null; error?: string | null } | null>;

export const httpUploader: Uploader = async (rec) => {
  try {
    const ack = await uploadAudio(rec.workspaceId, rec.blob, rec.clientRequestId);
    if (!ack?.source_id) return { ok: false, kind: "server", message: "The server did not return a receipt. We will try again." };
    return { ok: true, sourceId: ack.source_id, jobId: ack.job_id ?? null, conversationId: ack.conversation_id ?? null, state: ack.state ?? "received" };
  } catch (error) {
    if (!(error instanceof ApiError)) return { ok: false, kind: "network", message: "Sending was interrupted. The recording stays on this device." };
    if (error.code === "network_error" || error.status === 0)
      return { ok: false, kind: "network", message: "No connection. The recording stays on this device and will be sent again." };
    if (error.status === 401) return { ok: false, kind: "auth", message: "Sign in again to send this recording." };
    if (error.status === 403) return { ok: false, kind: "forbidden", message: error.message };
    if (error.status === 409) return { ok: false, kind: "conflict", message: error.message };
    if (error.status >= 500 || error.status === 429) return { ok: false, kind: "server", message: error.message };
    return { ok: false, kind: "rejected", message: error.message };
  }
};

export function mapJobStatus(state: string): QueueState | null {
  switch (state) {
    case "received":
      return "received";
    case "processing":
    case "retry_scheduled":
      return "processing";
    case "clarification":
      return "clarification";
    case "awaiting_confirmation":
      return "awaiting_confirmation";
    case "rejected":
    case "too_long":
    case "failed":
      return "failed";
    default:
      return null;
  }
}

export const httpStatusFetcher: StatusFetcher = async (rec) => {
  if (!rec.jobId) return null;
  try {
    const job = await voiceApi.job(rec.workspaceId, rec.jobId);
    const state = mapJobStatus(job.state);
    if (!state) return null;
    const draftId = job.draft_ids?.[0] ?? null;
    const error = job.error?.message ?? null;
    if (state === "awaiting_confirmation" && draftId) {
      try {
        const draft = await api.draft(rec.workspaceId, draftId);
        if (draft.status === "committed" && draft.receipt) return { state: "saved", draftId, error: null };
      } catch {
        // Draft lookup failure leaves the job-derived state in place.
      }
    }
    return { state, draftId, error };
  } catch {
    return null;
  }
};

function initialStateAfterUpload(state: string): QueueState {
  const mapped = mapJobStatus(state);
  return mapped === null || mapped === "received" ? "received" : mapped;
}

export const scopeKey = (userId: string, workspaceId: string) => `${userId}:${workspaceId}`;

export const UNSENT_STATES: QueueState[] = ["queued", "uploading", "failed"];
const RETRYABLE: QueueState[] = ["queued", "uploading"];

type Listener = () => void;

export interface FlushOutcome {
  sent: number;
  pending: number;
  failed: number;
  needsAuth: boolean;
}

export class RecordingQueue {
  private listeners = new Set<Listener>();
  private flushing = new Map<string, Promise<FlushOutcome>>();

  constructor(
    private backend: QueueBackend | null,
    private uploader: Uploader = httpUploader,
    private statusFetcher: StatusFetcher = httpStatusFetcher,
    private now: () => Date = () => new Date(),
  ) {}

  get available(): boolean {
    return this.backend !== null;
  }

  subscribe(fn: Listener): () => void {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  }

  private emit() {
    this.listeners.forEach((fn) => fn());
  }

  private requireBackend(): QueueBackend {
    if (!this.backend) throw new QueueUnavailableError();
    return this.backend;
  }

  async enqueue(blob: Blob, meta: RecordingMeta): Promise<QueuedRecording> {
    const backend = this.requireBackend();
    const id = meta.clientRequestId ?? randomId();
    const existing = await backend.get(id);
    if (existing) return existing;
    const ts = this.now().toISOString();
    const rec: QueuedRecording = {
      id,
      clientRequestId: id,
      scope: scopeKey(meta.userId, meta.workspaceId),
      userId: meta.userId,
      workspaceId: meta.workspaceId,
      blob,
      mimeType: meta.mimeType ?? (blob.type || "application/octet-stream"),
      durationMs: meta.durationMs ?? null,
      createdAt: ts,
      updatedAt: ts,
      state: "queued",
      attempts: 0,
      lastError: null,
      sourceId: null,
      jobId: null,
      conversationId: null,
      draftId: null,
    };
    try {
      await backend.put(rec);
    } catch (cause) {
      throw new QueueUnavailableError(
        cause instanceof Error && cause.name === "QuotaExceededError"
          ? "This device is out of storage, so the recording could not be kept. Free some space or keep this page open until it uploads."
          : undefined,
      );
    }
    this.emit();
    return rec;
  }

  async list(userId: string, workspaceId: string): Promise<QueuedRecording[]> {
    if (!this.backend) return [];
    const scope = scopeKey(userId, workspaceId);
    const all = await this.backend.list();
    return all.filter((r) => r.scope === scope).sort((a, b) => a.createdAt.localeCompare(b.createdAt));
  }

  async countUnsent(userId?: string): Promise<number> {
    if (!this.backend) return 0;
    const all = await this.backend.list();
    return all.filter((r) => (userId === undefined || r.userId === userId) && UNSENT_STATES.includes(r.state)).length;
  }

  private async update(id: string, patch: Partial<QueuedRecording>): Promise<QueuedRecording | undefined> {
    const backend = this.requireBackend();
    const rec = await backend.get(id);
    if (!rec) return undefined;
    const next = { ...rec, ...patch, updatedAt: this.now().toISOString() };
    await backend.put(next);
    this.emit();
    return next;
  }

  async retry(id: string): Promise<void> {
    await this.update(id, { state: "queued", lastError: null });
  }

  async remove(id: string): Promise<void> {
    if (!this.backend) return;
    await this.backend.delete(id);
    this.emit();
  }

  flush(userId: string, workspaceId: string): Promise<FlushOutcome> {
    const scope = scopeKey(userId, workspaceId);
    const running = this.flushing.get(scope);
    if (running) return running;
    const p = this.doFlush(userId, workspaceId).finally(() => this.flushing.delete(scope));
    this.flushing.set(scope, p);
    return p;
  }

  private async doFlush(userId: string, workspaceId: string): Promise<FlushOutcome> {
    const outcome: FlushOutcome = { sent: 0, pending: 0, failed: 0, needsAuth: false };
    if (!this.backend) return outcome;
    const items = (await this.list(userId, workspaceId)).filter((r) => RETRYABLE.includes(r.state));
    for (const item of items) {
      if (outcome.needsAuth) {
        outcome.pending += 1;
        continue;
      }
      const current = await this.update(item.id, { state: "uploading", attempts: item.attempts + 1 });
      if (!current) continue;
      const result = await this.uploader(current);
      if (result.ok) {
        await this.update(item.id, {
          state: initialStateAfterUpload(result.state),
          sourceId: result.sourceId,
          jobId: result.jobId,
          conversationId: result.conversationId,
          lastError: null,
        });
        outcome.sent += 1;
      } else if (result.kind === "network" || result.kind === "server") {
        await this.update(item.id, { state: "queued", lastError: result.message });
        outcome.pending += 1;
      } else if (result.kind === "auth") {
        await this.update(item.id, { state: "queued", lastError: result.message });
        outcome.needsAuth = true;
        outcome.pending += 1;
      } else {
        await this.update(item.id, { state: "failed", lastError: result.message });
        outcome.failed += 1;
      }
    }
    setLastSync(userId, workspaceId, this.now());
    return outcome;
  }

  async refreshStatuses(userId: string, workspaceId: string): Promise<void> {
    if (!this.backend) return;
    const items = (await this.list(userId, workspaceId)).filter(
      (r) => r.jobId && (r.state === "received" || r.state === "processing" || r.state === "clarification" || r.state === "awaiting_confirmation"),
    );
    for (const item of items) {
      const status = await this.statusFetcher(item);
      if (status && (status.state !== item.state || status.draftId !== item.draftId)) {
        await this.update(item.id, { state: status.state, draftId: status.draftId ?? item.draftId, lastError: status.error ?? null });
      }
    }
    if (items.length) setLastSync(userId, workspaceId, this.now());
  }

  async clear(filter?: { userId?: string; workspaceId?: string }): Promise<void> {
    if (!this.backend) return;
    const all = await this.backend.list();
    for (const r of all) {
      if (filter?.userId && r.userId !== filter.userId) continue;
      if (filter?.workspaceId && r.workspaceId !== filter.workspaceId) continue;
      await this.backend.delete(r.id);
    }
    this.emit();
  }
}

export function setLastSync(userId: string, workspaceId: string, at: Date): void {
  setItem("local", `offline_last_sync:${scopeKey(userId, workspaceId)}`, at.toISOString());
}

export function getLastSync(userId: string, workspaceId: string): string | null {
  return getItem("local", `offline_last_sync:${scopeKey(userId, workspaceId)}`);
}

let shared: RecordingQueue | null = null;

export function recordingQueue(): RecordingQueue {
  shared ??= new RecordingQueue(indexedDbBackend());
  return shared;
}

export function enqueueRecording(blob: Blob, meta: RecordingMeta): Promise<QueuedRecording> {
  return recordingQueue().enqueue(blob, meta);
}

export function flushQueue(userId: string, workspaceId: string): Promise<FlushOutcome> {
  return recordingQueue().flush(userId, workspaceId);
}

export function countUnsentRecordings(userId?: string): Promise<number> {
  return recordingQueue().countUnsent(userId);
}

export function clearOfflineQueue(filter?: { userId?: string; workspaceId?: string }): Promise<void> {
  return recordingQueue().clear(filter);
}

export const STATE_LABELS: Record<QueueState, { label: string; tone: "neutral" | "progress" | "action" | "done" | "error"; detail: string }> = {
  queued: { label: "Waiting to send", tone: "neutral", detail: "Kept on this device only. Not received by TradeScribe yet." },
  uploading: { label: "Sending…", tone: "progress", detail: "Uploading now. Not received yet." },
  received: { label: "Received", tone: "progress", detail: "TradeScribe has it. Nothing is saved to your books yet." },
  processing: { label: "Processing", tone: "progress", detail: "Listening and preparing a draft. Nothing is saved yet." },
  clarification: { label: "Needs your answer", tone: "action", detail: "A question needs answering before a draft can be made." },
  awaiting_confirmation: { label: "Check and confirm", tone: "action", detail: "A draft is ready. It is saved only after you confirm it." },
  saved: { label: "Saved", tone: "done", detail: "Confirmed and saved with a receipt." },
  failed: { label: "Not sent", tone: "error", detail: "This recording could not be accepted." },
};
