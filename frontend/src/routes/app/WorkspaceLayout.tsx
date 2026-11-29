import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo } from "react";
import {
  NavLink,
  Outlet,
  useMatch,
  useNavigate,
  useParams,
} from "react-router";
import { api, queryKeys } from "../../api/endpoints";
import { accountLabel, type Me } from "../../api/types";
import { Icon, type IconName } from "../../components/app/icons";
import { Logo } from "../../components/Logo";
import { PublicShell } from "../../components/PublicShell";
import { LinkButton, PageTitle } from "../../components/ui";
import { DayClosedBanner } from "../../features/dayclose/DayClosedBanner";
import { InboxBadge } from "../../features/inbox/InboxBadge";
import { OfflineSync } from "../../features/offline/OfflineSync";
import { ROLE_PRESET_LABELS } from "../../lib/format";
import { lastWorkspace } from "../../lib/storage";
import {
  WorkspaceContext,
  type WorkspaceContextValue,
} from "../../state/workspace";
import { RequireAuth } from "../RequireAuth";

export function WorkspaceLayout() {
  return <RequireAuth>{(me) => <WorkspaceShell me={me} />}</RequireAuth>;
}

function SampleBanner() {
  return (
    <div
      role="note"
      aria-label="Sample business notice"
      className="border-b border-accent-300 bg-accent-100 px-4 py-2 text-accent-900"
      data-testid="sample-banner"
    >
      <p className="mx-auto flex max-w-5xl items-center gap-2 text-sm font-semibold sm:text-base">
        <Icon name="info" className="size-5 text-accent-700" />
        <span>
          Sample business — fictional data. Nothing here is a real business or
          real money.
        </span>
      </p>
    </div>
  );
}

interface NavItem {
  to: string;
  label: string;
  icon: IconName;
  show?: (ctx: WorkspaceContextValue) => boolean;
}

// D40: Speak sits in the middle of the mobile bar; everything else is a read-only view.
const BOTTOM_NAV: NavItem[] = [
  { to: "", label: "Today", icon: "home" },
  { to: "parties", label: "Farmers & Buyers", icon: "users" },
  { to: "lots", label: "Lots", icon: "box" },
  { to: "assistant", label: "Speak", icon: "mic" },
  { to: "sales", label: "Sales", icon: "receipt" },
  { to: "money", label: "Money", icon: "wallet" },
  { to: "more", label: "More", icon: "more" },
];

const SIDEBAR_GROUPS: { title: string; items: NavItem[] }[] = [
  {
    title: "Daily work",
    items: [
      { to: "", label: "Today", icon: "home" },
      { to: "assistant", label: "Speak", icon: "mic" },
      { to: "parties", label: "Farmers & Buyers", icon: "users" },
      { to: "lots", label: "Lots", icon: "box" },
      { to: "sales", label: "Sales", icon: "receipt" },
      { to: "money", label: "Money", icon: "wallet" },
    ],
  },
  {
    title: "Books",
    items: [
      { to: "statements", label: "Statements", icon: "file" },
      {
        to: "reports",
        label: "Reports",
        icon: "chart",
        show: (c) => c.can("view_reports"),
      },
      {
        to: "day-close",
        label: "Close the day",
        icon: "calendar",
        show: (c) => c.can("close_day"),
      },
    ],
  },
  {
    title: "Business",
    items: [
      {
        to: "team",
        label: "Team",
        icon: "team",
        show: (c) => c.can("manage_staff"),
      },
      { to: "settings", label: "Settings", icon: "settings" },
      { to: "more", label: "More options", icon: "more" },
    ],
  },
];

function visible(items: NavItem[], ctx: WorkspaceContextValue): NavItem[] {
  return items.filter((i) => !i.show || i.show(ctx));
}

function BusinessIdentity({
  me,
  ctx,
  workspaceId,
}: {
  me: Me;
  ctx: WorkspaceContextValue;
  workspaceId: string;
}) {
  const navigate = useNavigate();
  if (me.memberships.length > 1) {
    return (
      <label className="flex min-w-0 flex-col">
        <span className="text-xs font-medium text-stone-600">Business</span>
        <span className="relative flex min-w-0 items-center">
          <select
            value={workspaceId}
            onChange={(e) => void navigate(`/w/${e.target.value}`)}
            className="-ml-1 min-h-11 w-full min-w-0 appearance-none truncate rounded-lg border border-transparent bg-transparent py-1 pr-8 pl-1 text-base font-bold text-stone-900 hover:border-stone-300 sm:text-lg"
            data-testid="business-switcher"
          >
            {me.memberships.map((m) => (
              <option key={m.workspace_id} value={m.workspace_id}>
                {m.workspace_name}
                {m.is_sample ? " (sample)" : ""}
              </option>
            ))}
          </select>
          <Icon
            name="chevronDown"
            className="pointer-events-none absolute right-1 size-5 text-stone-600"
          />
        </span>
      </label>
    );
  }
  return (
    <div className="min-w-0">
      <p className="text-xs font-medium text-stone-600">Business</p>
      <p
        className="truncate text-base font-bold text-stone-900 sm:text-lg"
        data-testid="business-name"
      >
        {ctx.businessName}
      </p>
    </div>
  );
}

function Sidebar({ ctx }: { ctx: WorkspaceContextValue }) {
  const linkClass = ({ isActive }: { isActive: boolean }) =>
    `group relative flex min-h-11 items-center gap-3 rounded-lg px-3 text-[0.95rem] font-medium transition-colors ${
      isActive
        ? "bg-brand-50 text-brand-800 font-semibold"
        : "text-stone-700 hover:bg-stone-100 hover:text-stone-900"
    }`;
  const role =
    ROLE_PRESET_LABELS[ctx.membership.role_preset]?.label ??
    ctx.membership.role_preset;
  return (
    <aside className="hidden w-64 shrink-0 border-r border-line bg-white lg:block">
      <div className="sticky top-0 flex h-dvh flex-col">
        <div className="flex h-16 items-center gap-2.5 border-b border-line px-5">
          <Logo size={30} />
          <span className="text-xl font-extrabold tracking-tight text-brand-900">
            Trade<span className="text-accent-700">Scribe</span>
          </span>
        </div>
        <nav aria-label="Main" className="flex-1 overflow-y-auto px-3 py-4">
          {SIDEBAR_GROUPS.map((group) => {
            const items = visible(group.items, ctx);
            if (items.length === 0) return null;
            return (
              <div key={group.title} className="mb-5">
                <p className="px-3 pb-1.5 text-xs font-semibold tracking-wide text-stone-500 uppercase">
                  {group.title}
                </p>
                <ul className="flex flex-col gap-0.5">
                  {items.map((item) => (
                    <li key={item.label}>
                      <NavLink
                        to={ctx.path(item.to)}
                        end={item.to === ""}
                        className={linkClass}
                      >
                        {({ isActive }) => (
                          <>
                            {isActive ? (
                              <span
                                className="absolute inset-y-2 left-0 w-1 rounded-r bg-brand-600"
                                aria-hidden="true"
                              />
                            ) : null}
                            <Icon
                              name={item.icon}
                              className={`size-5 ${isActive ? "text-brand-700" : "text-stone-500 group-hover:text-stone-700"}`}
                            />
                            {item.label}
                          </>
                        )}
                      </NavLink>
                    </li>
                  ))}
                </ul>
              </div>
            );
          })}
        </nav>
        <div className="border-t border-line px-5 py-4 text-sm">
          <p className="font-semibold text-stone-900">
            {ctx.me.user.is_sample ? "Sample user" : accountLabel(ctx.me.user)}
          </p>
          <p className="text-stone-600">{role}</p>
        </div>
      </div>
    </aside>
  );
}

function BottomNav({ ctx }: { ctx: WorkspaceContextValue }) {
  const items = visible(BOTTOM_NAV, ctx);
  return (
    <nav
      aria-label="Main"
      className="pb-safe fixed inset-x-0 bottom-0 z-20 border-t border-line bg-white shadow-nav lg:hidden"
    >
      <ul className="mx-auto flex max-w-2xl px-0.5 pt-1">
        {items.map((item) => (
          <li key={item.label} className="flex min-w-0 flex-1">
            <NavLink
              to={ctx.path(item.to)}
              end={item.to === ""}
              className={({ isActive }) =>
                `relative flex min-h-14 min-w-0 flex-1 flex-col items-center justify-center gap-0.5 rounded-lg px-0.5 text-center text-[11px] leading-tight font-semibold transition-colors ${
                  isActive
                    ? "text-brand-800"
                    : "text-stone-600 hover:text-stone-900"
                }`
              }
            >
              {({ isActive }) =>
                item.icon === "mic" ? (
                  <>
                    <span className="flex size-9 items-center justify-center rounded-full bg-brand-700 text-white shadow-raised">
                      <Icon name="mic" className="size-5" />
                    </span>
                    {item.label}
                  </>
                ) : (
                  <>
                    <span
                      className={`flex h-7 w-12 items-center justify-center rounded-full transition-colors ${isActive ? "bg-brand-100" : ""}`}
                    >
                      <Icon name={item.icon} className="size-5" />
                    </span>
                    {item.label}
                  </>
                )
              }
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}

function WorkspaceShell({ me }: { me: Me }) {
  const { workspaceId = "" } = useParams();
  const membership = me.memberships.find((m) => m.workspace_id === workspaceId);
  const isHome = useMatch("/w/:workspaceId") !== null;

  const workspaceQuery = useQuery({
    queryKey: queryKeys.workspace(workspaceId),
    queryFn: () => api.workspace(workspaceId),
    enabled: Boolean(membership),
    staleTime: 60_000,
  });

  useEffect(() => {
    if (membership) lastWorkspace.set(workspaceId);
  }, [membership, workspaceId]);

  const ctx = useMemo<WorkspaceContextValue | null>(() => {
    if (!membership) return null;
    const workspace = workspaceQuery.data;
    const base = `/w/${workspaceId}`;
    return {
      workspaceId,
      membership,
      memberships: me.memberships,
      workspace,
      me,
      isSample: membership.is_sample || Boolean(workspace?.is_sample),
      businessName: workspace?.business_name ?? membership.workspace_name,
      can: (c) => membership.capabilities.includes(c),
      path: (sub) => (sub ? `${base}/${sub}` : base),
    };
  }, [membership, workspaceQuery.data, workspaceId, me]);

  if (!ctx) {
    return (
      <PublicShell>
        <PageTitle sub="You are not a member of this business, or it does not exist.">
          No access to this business
        </PageTitle>
        <LinkButton
          to={me.memberships.length > 0 ? "/businesses" : "/"}
          variant="secondary"
        >
          {me.memberships.length > 0
            ? "Choose one of your businesses"
            : "Go to the start page"}
        </LinkButton>
      </PublicShell>
    );
  }

  return (
    <WorkspaceContext.Provider value={ctx}>
      <div className="min-h-dvh lg:flex">
        <Sidebar ctx={ctx} />
        <div className="flex min-h-dvh min-w-0 flex-1 flex-col">
          {ctx.isSample ? <SampleBanner /> : null}
          <OfflineSync />
          <DayClosedBanner />
          <header className="sticky top-0 z-20 border-b border-line bg-white/95 backdrop-blur supports-[backdrop-filter]:bg-white/85">
            <div
              className={`mx-auto flex min-h-16 items-center gap-3 px-4 py-1 sm:px-6 lg:px-8 ${isHome ? "max-w-6xl" : "max-w-3xl lg:max-w-4xl"}`}
            >
              <span className="lg:hidden">
                <Logo size={30} />
              </span>
              <div className="min-w-0 flex-1">
                <BusinessIdentity me={me} ctx={ctx} workspaceId={workspaceId} />
              </div>
              <InboxBadge />
            </div>
          </header>

          <main
            id="main"
            className={`mx-auto w-full flex-1 px-4 pt-5 pb-28 sm:px-6 sm:pt-6 lg:px-8 lg:pb-12 ${isHome ? "max-w-6xl" : "max-w-3xl lg:max-w-4xl"}`}
          >
            <Outlet />
          </main>
        </div>
        <BottomNav ctx={ctx} />
      </div>
    </WorkspaceContext.Provider>
  );
}
