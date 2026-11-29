import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router";
import { isApiError } from "../api/client";
import { api, queryKeys } from "../api/endpoints";
import { accountLabel } from "../api/types";
import { PublicShell } from "../components/PublicShell";
import { Alert, Button, LinkButton, Loading, PageTitle } from "../components/ui";
import { lastWorkspace, returnTo } from "../lib/storage";
import { useMe, useSignOut } from "../state/session";

export function InviteAccept() {
  const { token = "" } = useParams();
  const me = useMe();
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
    const go = (path: "/login" | "/signup") => {
      returnTo.set(`/invite/${encodeURIComponent(token)}`);
      void navigate(path);
    };
    body = (
      <>
        <p className="text-stone-700">
          You have been invited to join a business on TradeScribe. Log in, or create a free account, with the email address the
          invitation was sent to. You will come straight back here to accept.
        </p>
        <Button className="mt-4" block onClick={() => go("/login")}>
          Log in to accept
        </Button>
        <Button className="mt-2" block variant="secondary" onClick={() => go("/signup")}>
          Create an account
        </Button>
      </>
    );
  } else if (me.data.user.is_sample) {
    body = (
      <>
        <Alert tone="warning" live={false} title="You are in a sample session">
          Sample sessions cannot join real businesses. Sign out of the sample, then log in with your email.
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
          Signed in as <span className="font-semibold">{accountLabel(me.data.user)}</span>. Accepting adds this business to
          your account with the role the owner chose.
        </p>
        {accept.error ? (
          <div className="mt-4">
            <Alert tone="error" title="Could not accept this invitation">
              {isApiError(accept.error, "not_found") || isApiError(accept.error, "forbidden") || (isApiError(accept.error) && accept.error.status === 403)
                ? "This invitation is not for the email address you are signed in with, or it has expired, been used or been withdrawn. Sign in with the invited email, or ask the owner for a new invitation."
                : accept.error.message}
            </Alert>
          </div>
        ) : null}
        <Button className="mt-4" block loading={accept.isPending} loadingText="Accepting…" onClick={() => accept.mutate()}>
          Accept invitation
        </Button>
        <Button
          className="mt-2"
          block
          variant="secondary"
          onClick={async () => {
            await signOut();
            returnTo.set(`/invite/${encodeURIComponent(token)}`);
            await navigate("/login");
          }}
        >
          Use a different account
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
