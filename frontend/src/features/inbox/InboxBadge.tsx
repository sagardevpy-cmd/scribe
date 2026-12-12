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
      className="focus-ring press relative inline-flex size-11 shrink-0 items-center justify-center rounded-full border border-line bg-white/80 text-stone-800 shadow-card hover:border-brand-300 hover:bg-brand-50 hover:text-brand-800 aria-[current=page]:border-brand-300 aria-[current=page]:bg-brand-50 aria-[current=page]:text-brand-800"
      data-testid="inbox-link"
    >
      <svg viewBox="0 0 24 24" className="size-[1.35rem]" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
        <path d="M6 8a6 6 0 1 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10.3 21a1.94 1.94 0 0 0 3.4 0" />
      </svg>
      {count > 0 ? (
        <span className="animate-pop absolute -top-1 -right-1 min-w-5 rounded-full bg-gradient-to-b from-red-600 to-red-700 px-1 text-center text-xs leading-5 font-bold text-white tabular shadow-sm ring-2 ring-white" aria-hidden="true" data-testid="inbox-unread">
          {count > 99 ? "99+" : count}
        </span>
      ) : null}
    </NavLink>
  );
}
