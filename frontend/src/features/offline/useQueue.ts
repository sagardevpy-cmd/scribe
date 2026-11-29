import { useEffect, useState } from "react";
import { getLastSync, recordingQueue, type QueuedRecording } from "./queue";

interface Snapshot {
  scope: string;
  items: QueuedRecording[];
  lastSync: string | null;
}

export function useRecordingQueue(userId: string, workspaceId: string) {
  const queue = recordingQueue();
  const scope = `${userId}:${workspaceId}`;
  const [snap, setSnap] = useState<Snapshot | null>(null);

  useEffect(() => {
    let alive = true;
    const load = () => {
      queue
        .list(userId, workspaceId)
        .catch(() => [] as QueuedRecording[])
        .then((items) => {
          if (alive) setSnap({ scope, items, lastSync: getLastSync(userId, workspaceId) });
        })
        .catch(() => undefined);
    };
    load();
    const unsubscribe = queue.subscribe(load);
    return () => {
      alive = false;
      unsubscribe();
    };
  }, [queue, scope, userId, workspaceId]);

  const current = snap?.scope === scope ? snap : null;
  return {
    queue,
    items: current?.items ?? [],
    lastSync: current?.lastSync ?? getLastSync(userId, workspaceId),
    loaded: current !== null,
    available: queue.available,
  };
}
