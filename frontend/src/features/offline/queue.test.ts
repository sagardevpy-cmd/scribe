import { describe, expect, it } from "vitest";
import { mapJobStatus, memoryBackend, QueueUnavailableError, RecordingQueue, type QueuedRecording, type StatusFetcher, type UploadResult } from "./queue";

const blob = () => new Blob([new Uint8Array([1, 2, 3])], { type: "audio/webm" });

function setup(results: UploadResult[], status: StatusFetcher = () => Promise.resolve(null)) {
  const seen: QueuedRecording[] = [];
  const uploader = (rec: QueuedRecording) => {
    seen.push(rec);
    return Promise.resolve(results.shift() ?? { ok: false as const, kind: "network" as const, message: "offline" });
  };
  const q = new RecordingQueue(memoryBackend(), uploader, status);
  return { q, seen };
}

describe("RecordingQueue", () => {
  it("scopes items by user and workspace", async () => {
    const { q } = setup([]);
    await q.enqueue(blob(), { userId: "u1", workspaceId: "w1" });
    await q.enqueue(blob(), { userId: "u1", workspaceId: "w2" });
    await q.enqueue(blob(), { userId: "u2", workspaceId: "w1" });
    expect(await q.list("u1", "w1")).toHaveLength(1);
    expect(await q.list("u1", "w2")).toHaveLength(1);
    expect(await q.countUnsent("u1")).toBe(2);
    expect(await q.countUnsent()).toBe(3);
  });

  it("keeps a queued item on network failure and retries with the same client request id", async () => {
    const { q, seen } = setup([
      { ok: false, kind: "network", message: "offline" },
      { ok: true, sourceId: "s1", jobId: "j1", state: "received", conversationId: "c1" },
    ]);
    const rec = await q.enqueue(blob(), { userId: "u", workspaceId: "w", clientRequestId: "req-1" });
    expect(rec.state).toBe("queued");
    const first = await q.flush("u", "w");
    expect(first).toMatchObject({ sent: 0, pending: 1 });
    expect((await q.list("u", "w"))[0]!.state).toBe("queued");
    const second = await q.flush("u", "w");
    expect(second.sent).toBe(1);
    expect(seen.map((s) => s.clientRequestId)).toEqual(["req-1", "req-1"]);
    const [after] = await q.list("u", "w");
    expect(after).toMatchObject({ state: "received", sourceId: "s1", jobId: "j1", conversationId: "c1", attempts: 2 });
  });

  it("never marks an item saved from an upload ack alone", async () => {
    const { q } = setup([{ ok: true, sourceId: "s1", jobId: "j1", state: "awaiting_confirmation", conversationId: "c1" }]);
    await q.enqueue(blob(), { userId: "u", workspaceId: "w" });
    await q.flush("u", "w");
    expect((await q.list("u", "w"))[0]!.state).not.toBe("saved");
  });

  it("stops on auth failure and keeps the rest queued", async () => {
    const { q, seen } = setup([{ ok: false, kind: "auth", message: "sign in" }]);
    await q.enqueue(blob(), { userId: "u", workspaceId: "w", clientRequestId: "a" });
    await q.enqueue(blob(), { userId: "u", workspaceId: "w", clientRequestId: "b" });
    const out = await q.flush("u", "w");
    expect(out.needsAuth).toBe(true);
    expect(out.pending).toBe(2);
    expect(seen).toHaveLength(1);
    expect((await q.list("u", "w")).every((r) => r.state === "queued")).toBe(true);
  });

  it("marks conflicting or forbidden uploads failed without deleting them", async () => {
    const { q } = setup([
      { ok: false, kind: "conflict", message: "different content" },
      { ok: false, kind: "forbidden", message: "revoked" },
    ]);
    await q.enqueue(blob(), { userId: "u", workspaceId: "w", clientRequestId: "a" });
    await q.enqueue(blob(), { userId: "u", workspaceId: "w", clientRequestId: "b" });
    const out = await q.flush("u", "w");
    expect(out.failed).toBe(2);
    const items = await q.list("u", "w");
    expect(items.map((i) => i.state)).toEqual(["failed", "failed"]);
    expect(await q.countUnsent("u")).toBe(2);
  });

  it("enqueue is idempotent per client request id", async () => {
    const { q } = setup([]);
    await q.enqueue(blob(), { userId: "u", workspaceId: "w", clientRequestId: "same" });
    await q.enqueue(blob(), { userId: "u", workspaceId: "w", clientRequestId: "same" });
    expect(await q.list("u", "w")).toHaveLength(1);
  });

  it("refreshes statuses from the job endpoint and only then shows saved", async () => {
    const { q } = setup([{ ok: true, sourceId: "s1", jobId: "j1", state: "received", conversationId: "c1" }], () => Promise.resolve({ state: "saved" as const, draftId: "d1" }));
    await q.enqueue(blob(), { userId: "u", workspaceId: "w" });
    await q.flush("u", "w");
    await q.refreshStatuses("u", "w");
    expect((await q.list("u", "w"))[0]).toMatchObject({ state: "saved", draftId: "d1" });
  });

  it("clears items for a user", async () => {
    const { q } = setup([]);
    await q.enqueue(blob(), { userId: "u1", workspaceId: "w" });
    await q.enqueue(blob(), { userId: "u2", workspaceId: "w" });
    await q.clear({ userId: "u1" });
    expect(await q.countUnsent()).toBe(1);
    await q.clear();
    expect(await q.countUnsent()).toBe(0);
  });

  it("reports unavailable storage honestly", async () => {
    const q = new RecordingQueue(null);
    expect(q.available).toBe(false);
    await expect(q.enqueue(blob(), { userId: "u", workspaceId: "w" })).rejects.toBeInstanceOf(QueueUnavailableError);
    expect(await q.list("u", "w")).toEqual([]);
  });

  it("maps job lifecycle states", () => {
    expect(mapJobStatus("processing")).toBe("processing");
    expect(mapJobStatus("retry_scheduled")).toBe("processing");
    expect(mapJobStatus("awaiting_confirmation")).toBe("awaiting_confirmation");
    expect(mapJobStatus("clarification")).toBe("clarification");
    expect(mapJobStatus("rejected")).toBe("failed");
    expect(mapJobStatus("too_long")).toBe("failed");
    expect(mapJobStatus("failed")).toBe("failed");
    expect(mapJobStatus("weird")).toBeNull();
  });
});
