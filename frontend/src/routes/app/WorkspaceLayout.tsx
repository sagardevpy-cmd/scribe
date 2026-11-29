import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo } from "react";
import { NavLink, Outlet, useNavigate, useParams } from "react-router";
import { api, queryKeys } from "../../api/endpoints";
import type { Me } from "../../api/types";
import { Logo } from "../../components/Logo";
import { PublicShell } from "../../components/PublicShell";
import { LinkButton, PageTitle } from "../../components/ui";
import { DayClosedBanner } from "../../features/dayclose/DayClosedBanner";
import { InboxBadge } from "../../features/inbox/InboxBadge";
import { OfflineSync } from "../../features/offline/OfflineSync";
import { lastWorkspace } from "../../lib/storage";
import { WorkspaceContext, type WorkspaceContextValue } from "../../state/workspace";
import { RequireAuth } from "../RequireAuth";

export function WorkspaceLayout() {
  return <RequireAuth>{(me) => <WorkspaceShell me={me} />}</RequireAuth>;
}

function SampleBanner() {
  return (
    <div role="note" aria-label="Sample workspace notice" className="border-b-2 border-amber-500 bg-amber-100 px-4 py-2 text-amber-950" data-testid="sample-banner">
      <p className="mx-auto max-w-3xl text-sm font-bold sm:text-base">
        Sample workspace — fictional data. Nothing here is a real business or real money.
      </p>
    </div>
  );
}

const NAV = [
  { to: "", label: "Home", icon: "M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z" },
  { to: "lots", label: "Lots", icon: "M4 7h16v12H4zM4 7l3-3h10l3 3M9 11h6" },
  { to: "parties", label: "Parties", icon: "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM2 21v-1a6 6 0 0 1 12 0v1M17 11a3 3 0 1 0 0-6M22 21v-1a5 5 0 0 0-4-4.9" },
  { to: "more", label: "More", icon: "M5 12h.01M12 12h.01M19 12h.01" },
];

function NavIcon({ d }: { d: string }) {
  return (
    <svg viewBox="0 0 24 24" className="size-6" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d={d} />
    </svg>
  );
}

function WorkspaceShell({ me }: { me: Me }) {
  const { workspaceId = "" } = useParams();
  const navigate = useNavigate();
  const membership = me.memberships.find((m) => m.workspace_id === workspaceId);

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
        <PageTitle sub="You are not a member of this business, or it does not exist.">No access to this business</PageTitle>
        <LinkButton to={me.memberships.length > 0 ? "/businesses" : "/"} variant="secondary">
          {me.memberships.length > 0 ? "Choose one of your businesses" : "Go to the start page"}
        </LinkButton>
      </PublicShell>
    );
  }

  const navClass = ({ isActive }: { isActive: boolean }) =>
    `flex min-h-14 flex-1 flex-col items-center justify-center gap-0.5 rounded-lg px-1 text-xs font-semibold sm:min-h-11 sm:flex-row sm:gap-2 sm:px-3 sm:text-base ${
      isActive ? "text-brand-800 sm:bg-brand-50" : "text-stone-700 hover:text-brand-900"
    }`;

  return (
    <WorkspaceContext.Provider value={ctx}>
      <div className="flex min-h-dvh flex-col">
        {ctx.isSample ? <SampleBanner /> : null}
        <OfflineSync />
        <DayClosedBanner />
        <header className="sticky top-0 z-20 border-b border-stone-200 bg-white/95 backdrop-blur">
          <div className="mx-auto flex min-h-14 max-w-3xl items-center gap-3 px-4 py-1">
            <Logo size={26} />
            <div className="min-w-0 flex-1">
              {me.memberships.length > 1 ? (
                <label className="flex flex-col">
                  <span className="text-xs font-semibold text-stone-600">Business</span>
                  <select
                    value={workspaceId}
                    onChange={(e) => void navigate(`/w/${e.target.value}`)}
                    className="-ml-1 min-h-11 max-w-full truncate rounded-lg border border-transparent bg-transparent px-1 text-lg font-bold text-stone-900 hover:border-stone-300"
                    data-testid="business-switcher"
                  >
                    {me.memberships.map((m) => (
                      <option key={m.workspace_id} value={m.workspace_id}>
                        {m.workspace_name}
                        {m.is_sample ? " (sample)" : ""}
                      </option>
                    ))}
                  </select>
                </label>
              ) : (
                <p className="truncate text-lg font-bold text-stone-900" data-testid="business-name">
                  {ctx.businessName}
                </p>
              )}
            </div>
            <nav aria-label="Main" className="hidden sm:block">
              <ul className="flex gap-1">
                {NAV.map((item) => (
                  <li key={item.label}>
                    <NavLink to={ctx.path(item.to)} end={item.to === ""} className={navClass}>
                      {item.label}
                    </NavLink>
                  </li>
                ))}
              </ul>
            </nav>
            <InboxBadge />
          </div>
        </header>

        <main id="main" className="mx-auto w-full max-w-3xl flex-1 px-4 pt-5 pb-28 sm:pb-10">
          <Outlet />
        </main>

        <nav aria-label="Main" className="pb-safe fixed inset-x-0 bottom-0 z-20 border-t border-stone-200 bg-white sm:hidden">
          <ul className="mx-auto flex max-w-3xl px-1 pt-1">
            {NAV.map((item) => (
              <li key={item.label} className="flex flex-1">
                <NavLink to={ctx.path(item.to)} end={item.to === ""} className={navClass}>
                  <NavIcon d={item.icon} />
                  {item.label}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
      </div>
    </WorkspaceContext.Provider>
  );
}
