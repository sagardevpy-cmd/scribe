import { useState } from "react";
import { Link } from "react-router";
import { Button, Card, PageTitle } from "../../components/ui";
import { ROLE_PRESET_LABELS } from "../../lib/format";
import { useSignOut } from "../../state/session";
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
  const [busy, setBusy] = useState(false);
  return (
    <>
      <PageTitle>More</PageTitle>
      <ul className="flex flex-col gap-2">
        {ws.can("manage_staff") ? <MenuLink to={ws.path("team")} title="Team" description="Invite munims and see who has access" /> : null}
        <MenuLink to={ws.path("settings")} title="Settings" description="Business details and charges" />
        {ws.memberships.length > 1 ? <MenuLink to="/businesses" title="Switch business" description="Open another business you belong to" /> : null}
        {!ws.me.user.is_sample ? <MenuLink to="/onboarding" title="Set up another business" description="Keep a separate set of books" /> : null}
      </ul>
      <Card className="mt-6">
        <p className="text-stone-700">
          Signed in as <span className="font-semibold tabular">{ws.me.user.is_sample ? "sample user" : ws.me.user.phone_masked}</span>
        </p>
        <p className="text-sm text-stone-600">Your role here: {ROLE_PRESET_LABELS[ws.membership.role_preset]?.label ?? ws.membership.role_preset}</p>
        <Button
          variant="danger"
          block
          className="mt-3"
          loading={busy}
          loadingText="Signing out…"
          onClick={() => {
            setBusy(true);
            void signOut();
          }}
        >
          Sign out
        </Button>
      </Card>
    </>
  );
}
