import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { s4api, s4keys, type Notification } from "../../api/s4";
import { Alert, Button, Card, Loading, PageTitle } from "../../components/ui";
import { formatDateTime } from "../../lib/format";
import { useWorkspace } from "../../state/workspace";
import { errorText } from "../dayclose/errors";
import { targetPath, unreadCount, useNotifications } from "./hooks";

export function InboxPage() {
  const ws = useWorkspace();
  const queryClient = useQueryClient();
  const q = useNotifications(ws.workspaceId);
  const invalidate = () => queryClient.invalidateQueries({ queryKey: s4keys.notifications(ws.workspaceId) });
  const readOne = useMutation({ mutationFn: (id: string) => s4api.markRead(ws.workspaceId, id), onSettled: invalidate });
  const readAll = useMutation({ mutationFn: () => s4api.markAllRead(ws.workspaceId), onSettled: invalidate });

  if (q.isPending) return <Loading label="Loading alerts…" />;
  const count = unreadCount(q.data);
  return (
    <>
      <PageTitle sub={count > 0 ? `${count} unread` : "You are all caught up."}>Alerts</PageTitle>
      {q.isError ? <Alert tone="error">{errorText(q.error)}</Alert> : null}
      {q.data === null ? (
        <Alert tone="info" live={false}>
          Alerts are not available on this server yet.
        </Alert>
      ) : null}
      {q.data && q.data.items.length === 0 ? (
        <Card>
          <p className="text-stone-700" data-testid="inbox-empty">
            No alerts yet. Corrections by trusted munims, reminders and pending-work reports will appear here.
          </p>
        </Card>
      ) : null}
      {q.data && q.data.items.length > 0 ? (
        <>
          {count > 0 ? (
            <Button variant="secondary" className="mb-3" onClick={() => readAll.mutate()} loading={readAll.isPending} loadingText="Marking…">
              Mark all as read
            </Button>
          ) : null}
          <ul className="flex flex-col gap-2" data-testid="inbox-list">
            {q.data.items.map((n) => (
              <NotificationItem key={n.id} n={n} onRead={() => readOne.mutate(n.id)} />
            ))}
          </ul>
        </>
      ) : null}
    </>
  );
}

function NotificationItem({ n, onRead }: { n: Notification; onRead: () => void }) {
  const ws = useWorkspace();
  const to = targetPath(n.target);
  const unread = !n.read_at;
  return (
    <li className={`rounded-2xl border bg-white p-4 shadow-sm ${unread ? "border-l-4 border-brand-700" : "border-stone-200"}`}>
      <p className="font-bold">
        {unread ? <span className="sr-only">Unread: </span> : null}
        {n.title}
      </p>
      {n.body ? <p className="text-stone-800">{n.body}</p> : null}
      <p className="text-sm text-stone-600">{formatDateTime(n.created_at)}</p>
      <div className="mt-2 flex flex-wrap gap-2">
        {to ? (
          <Link to={ws.path(to)} onClick={unread ? onRead : undefined} className="inline-flex min-h-11 items-center font-semibold text-brand-900 underline underline-offset-4">
            {n.kind.startsWith("amendment") ? "Open the corrected record" : "Open"}
          </Link>
        ) : null}
        {!to && n.target?.type === "receipt" ? (
          <span className="inline-flex min-h-11 items-center text-sm text-stone-700">
            Receipt <span className="ml-1 font-mono font-semibold">{n.target.id}</span>
          </span>
        ) : null}
        {unread ? (
          <Button variant="ghost" onClick={onRead}>
            Mark as read
          </Button>
        ) : null}
      </div>
    </li>
  );
}
