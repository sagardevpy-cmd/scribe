import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";
import type { Me } from "../api/types";
import { PublicShell } from "../components/PublicShell";
import { Alert, Loading, PageTitle } from "../components/ui";
import { returnTo } from "../lib/storage";
import { useMe } from "../state/session";

export function RequireAuth({ children }: { children: (me: Me) => ReactNode }) {
  const me = useMe();
  const location = useLocation();
  if (me.isPending) {
    return (
      <PublicShell>
        <Loading label="Checking your session…" />
      </PublicShell>
    );
  }
  if (me.isError) {
    return (
      <PublicShell>
        <PageTitle>Could not load your account</PageTitle>
        <Alert tone="error">{me.error.message}</Alert>
      </PublicShell>
    );
  }
  if (!me.data) {
    returnTo.set(location.pathname + location.search);
    return <Navigate to="/login" replace />;
  }
  return <>{children(me.data)}</>;
}
