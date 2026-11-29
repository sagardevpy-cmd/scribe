import { useEffect, useState } from "react";
import { Link } from "react-router";
import { useWorkspace } from "../../state/workspace";
import { UNSENT_STATES } from "./queue";
import { useRecordingQueue } from "./useQueue";

export function OfflineSync() {
  const ws = useWorkspace();
  const userId = ws.me.user.id;
  const { queue, items } = useRecordingQueue(userId, ws.workspaceId);
  const [online, setOnline] = useState(() => (typeof navigator === "undefined" ? true : navigator.onLine));

  useEffect(() => {
    if (!queue.available) return;
    const sync = () => {
      if (!navigator.onLine) return;
      void queue.flush(userId, ws.workspaceId).then(() => queue.refreshStatuses(userId, ws.workspaceId));
    };
    const goOnline = () => {
      setOnline(true);
      sync();
    };
    const goOffline = () => setOnline(false);
    window.addEventListener("online", goOnline);
    window.addEventListener("offline", goOffline);
    sync();
    const id = window.setInterval(sync, 30_000);
    return () => {
      window.removeEventListener("online", goOnline);
      window.removeEventListener("offline", goOffline);
      window.clearInterval(id);
    };
  }, [queue, userId, ws.workspaceId]);

  const unsent = items.filter((i) => UNSENT_STATES.includes(i.state)).length;
  if (online && unsent === 0) return null;
  return (
    <div role="status" className="border-b-2 border-amber-500 bg-amber-50 px-4 py-2 text-amber-950" data-testid="offline-status">
      <p className="mx-auto max-w-3xl text-sm sm:text-base">
        {!online ? <strong>You are offline. </strong> : null}
        {unsent > 0 ? (
          <>
            {unsent} recording{unsent === 1 ? "" : "s"} waiting to send — kept on this device only, not saved yet.{" "}
            <Link to={ws.path("offline")} className="font-semibold underline underline-offset-2">
              View
            </Link>
          </>
        ) : (
          "Changes cannot be sent until you are back online."
        )}
      </p>
    </div>
  );
}
