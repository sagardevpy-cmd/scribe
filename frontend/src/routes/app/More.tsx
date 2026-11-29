import { Link } from "react-router";
import { Card, PageTitle } from "../../components/ui";
import { SignOutButton } from "../../features/offline/SignOutButton";
import { ROLE_PRESET_LABELS } from "../../lib/format";
import { accountLabel } from "../../api/types";
import { useSignOut, useWhatsAppEnabled } from "../../state/session";
import { useWorkspace } from "../../state/workspace";

function MenuLink({ to, title, description }: { to: string; title: string; description: string }) {
  return (
    <li>
      <Link to={to} className="flex min-h-16 flex-col justify-center rounded-2xl border border-stone-200 bg-white px-4 py-3 shadow-sm hover:border-brand-700">
        <span className="text-lg font-bold">{title}</span>
        <span className="text-sm text-stone-700">{description}</span>
      </Link>
    </li>
  );
}

export function More() {
  const ws = useWorkspace();
  const signOut = useSignOut();
  const whatsappEnabled = useWhatsAppEnabled();
  return (
    <>
      <PageTitle>More</PageTitle>
      <ul className="flex flex-col gap-2">
        {ws.can("record_payments") ? <MenuLink to={ws.path("money")} title="Money" description="Collections, payouts, advances and labour payments" /> : null}
        <MenuLink to={ws.path("statements")} title="Statements" description="Lot patti, farmer daily patti and buyer statements" />
        {ws.can("view_reports") ? <MenuLink to={ws.path("reports")} title="Reports" description="Day summary, dues, payables, stock, cash and CSV export" /> : null}
        {ws.can("manage_staff") ? <MenuLink to={ws.path("team")} title="Team" description="Invite munims and see who has access" /> : null}
        {ws.can("close_day") ? <MenuLink to={ws.path("day-close")} title="Close the day" description="Review pending work, open lots and close today" /> : null}
        <MenuLink to={ws.path("inbox")} title="Alerts" description="Corrections, reminders and pending-work reports" />
        <MenuLink to={ws.path("settings")} title="Settings" description="Business details, charges and your password" />
        <MenuLink to={ws.path("preferences")} title="My preferences" description="Your language and alerts" />
        {whatsappEnabled ? <MenuLink to={ws.path("whatsapp")} title="Connect WhatsApp" description="Optional: also work through WhatsApp" /> : null}
        <MenuLink to={ws.path("offline")} title="Unsent recordings" description="Recordings waiting on this device" />
        {ws.memberships.length > 1 ? <MenuLink to="/businesses" title="Switch business" description="Open another business you belong to" /> : null}
        {!ws.me.user.is_sample ? <MenuLink to="/onboarding" title="Set up another business" description="Keep a separate set of books" /> : null}
      </ul>
      <Card className="mt-6">
        <p className="text-stone-700">
          Signed in as <span className="font-semibold">{ws.me.user.is_sample ? "sample user" : accountLabel(ws.me.user)}</span>
        </p>
        <p className="text-sm text-stone-600">Your role here: {ROLE_PRESET_LABELS[ws.membership.role_preset]?.label ?? ws.membership.role_preset}</p>
        <SignOutButton userId={ws.me.user.id} signOut={signOut} />
      </Card>
    </>
  );
}
