import { Navigate } from "react-router";
import { Loading } from "../components/ui";
import { HomePage } from "../features/marketing/HomePage";
import { homePathFor, useMe } from "../state/session";

export function Landing() {
  const me = useMe();
  if (me.isPending) {
    return (
      <main id="main" className="flex min-h-dvh items-center justify-center bg-white">
        <Loading label="Loading…" />
      </main>
    );
  }
  const signedIn = me.data ?? null;
  if (signedIn && signedIn.memberships.length > 0) return <Navigate to={homePathFor(signedIn)} replace />;
  if (signedIn && !signedIn.user.is_sample && signedIn.memberships.length === 0) return <Navigate to="/onboarding" replace />;
  return <HomePage />;
}
