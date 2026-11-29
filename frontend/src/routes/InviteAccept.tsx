import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router";
import { isApiError } from "../api/client";
import { api, queryKeys } from "../api/endpoints";
import { PublicShell } from "../components/PublicShell";
import { Alert, Button, LinkButton, Loading, PageTitle } from "../components/ui";
import { lastWorkspace, returnTo } from "../lib/storage";
import { useConfig, useMe, useSignOut } from "../state/session";

export function InviteAccept() {
  const { token = "" } = useParams();
  const me = useMe();
  const config = useConfig();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const signOut = useSignOut();

  const accept = useMutation({
    mutationFn: () => api.acceptInvite(token),
    onSuccess: async (data) => {
      const before = new Set(me.data?.memberships.map((m) => m.workspace_id) ?? []);
      queryClient.setQueryData(queryKeys.me, data);
      const joined = data.memberships.find((m) => !before.has(m.workspace_id)) ?? data.memberships[0];
      if (joined) {
        lastWorkspace.set(joined.workspace_id);
        await navigate(`/w/${joined.workspace_id}`, { replace: true });
      }
    },
  });

  let body;
  if (me.isPending) body = <Loading />;
  else if (!me.data) {
    body = (
      <>
        <p className="text-stone-700">
          You have been invited to join a business on TradeScribe. Sign in with the phone number the invitation was sent to,
          then come back to accept.
        </p>
        {config.data && !config.data.providers.sms.configured ? (
          <div className="mt-4">
            <Alert tone="warning" live={false} title="Phone sign-in is not available yet">
              SMS has not been set up on this server, so invitations cannot be accepted right now.
            </Alert>
          </div>
        ) : (
          <Button className="mt-4" block onClick={() => { returnTo.set(`/invite/${encodeURIComponent(token)}`); void navigate("/login"); }}>
            Sign in with your phone
          </Button>
        )}
      </>
    );
  } else if (me.data.user.is_sample) {
    body = (
      <>
        <Alert tone="warning" live={false} title="You are in a sample session">
          Sample sessions cannot join real businesses. Sign out of the sample, then sign in with your phone.
        </Alert>
        <Button className="mt-4" variant="secondary" onClick={() => void signOut()}>
          Sign out of the sample
        </Button>
      </>
    );
  } else {
    body = (
      <>
        <p className="text-stone-700">
          Signed in as <span className="font-semibold tabular">{me.data.user.phone_masked}</span>. Accepting adds this business to
          your account with the role the owner chose.
        </p>
        {accept.error ? (
          <div className="mt-4">
            <Alert tone="error" title="Could not accept this invitation">
              {isApiError(accept.error, "not_found")
                ? "This invitation is not for your phone number, or it has expired, been used or been withdrawn. Ask the owner for a new one."
                : accept.error.message}
            </Alert>
          </div>
        ) : null}
        <Button className="mt-4" block loading={accept.isPending} loadingText="Accepting…" onClick={() => accept.mutate()}>
          Accept invitation
        </Button>
        <LinkButton to="/" variant="ghost" className="mt-2">
          Not now
        </LinkButton>
      </>
    );
  }

  return (
    <PublicShell>
      <PageTitle>Join a business</PageTitle>
      {body}
    </PublicShell>
  );
}
