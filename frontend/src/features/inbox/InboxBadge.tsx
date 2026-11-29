import { NavLink } from "react-router";
import { useWorkspace } from "../../state/workspace";
import { unreadCount, useNotifications } from "./hooks";

export function InboxBadge() {
  const ws = useWorkspace();
  const q = useNotifications(ws.workspaceId);
  const count = unreadCount(q.data);
  const label = count > 0 ? `Alerts, ${count} unread` : "Alerts";
  return (
    <NavLink
      to={ws.path("inbox")}
      aria-label={label}
      className="relative inline-flex size-11 shrink-0 items-center justify-center rounded-lg text-stone-800 hover:bg-brand-50"
      data-testid="inbox-link"
    >
      <svg viewBox="0 0 24 24" className="size-6" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
        <path d="M6 8a6 6 0 1 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10.3 21a1.94 1.94 0 0 0 3.4 0" />
      </svg>
      {count > 0 ? (
        <span className="absolute -top-0.5 -right-0.5 min-w-5 rounded-full bg-red-700 px-1 text-center text-xs font-bold text-white tabular" aria-hidden="true" data-testid="inbox-unread">
          {count > 99 ? "99+" : count}
        </span>
      ) : null}
    </NavLink>
  );
}
