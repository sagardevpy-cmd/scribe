import { Link } from "react-router";
import { canonicalPartyIds } from "../../api/client";
import { Alert } from "../../components/ui";
import { useWorkspace } from "../../state/workspace";

/** Shown when the server rejects a draft because a chosen party was merged into another (422 party_merged). */
export function MergedPartyNotice({ error }: { error: unknown }) {
  const ws = useWorkspace();
  const ids = Array.from(new Set(Object.values(canonicalPartyIds(error))));
  if (!ids.length) return null;
  return (
    <div data-testid="party-merged-notice">
      <Alert tone="warning" title="That person was merged into another record">
        Choose the kept record instead.
        <ul className="mt-1">
          {ids.map((id) => (
            <li key={id}>
              <Link to={ws.path(`parties/${id}`)} className="inline-flex min-h-11 items-center font-semibold underline underline-offset-4">
                Open the kept record
              </Link>
            </li>
          ))}
        </ul>
      </Alert>
    </div>
  );
}
