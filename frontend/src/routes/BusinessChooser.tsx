import { Link } from "react-router";
import { PublicShell } from "../components/PublicShell";
import { LinkButton, PageTitle } from "../components/ui";
import { ROLE_PRESET_LABELS } from "../lib/format";
import { RequireAuth } from "./RequireAuth";

export function BusinessChooser() {
  return (
    <RequireAuth>
      {(me) => (
        <PublicShell>
          <PageTitle sub="Each business keeps its own records. Choose which one to open.">Choose a business</PageTitle>
          {me.memberships.length === 0 ? (
            <p className="text-stone-700">You are not part of any business yet.</p>
          ) : (
            <ul className="flex flex-col gap-3">
              {me.memberships.map((m) => (
                <li key={m.membership_id}>
                  <Link
                    to={`/w/${m.workspace_id}`}
                    className="flex min-h-16 flex-col justify-center rounded-2xl border-2 border-stone-300 bg-white px-4 py-3 hover:border-brand-800"
                  >
                    <span className="text-lg font-bold">{m.workspace_name}</span>
                    <span className="text-sm text-stone-600">
                      {ROLE_PRESET_LABELS[m.role_preset]?.label ?? m.role_preset}
                      {m.is_sample ? " · Sample, fictional data" : ""}
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
          {!me.user.is_sample ? (
            <LinkButton to="/onboarding" variant="secondary" className="mt-6">
              Set up another business
            </LinkButton>
          ) : null}
        </PublicShell>
      )}
    </RequireAuth>
  );
}
