import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router";
import { api, queryKeys } from "../api/endpoints";
import type { AppConfig } from "../api/types";
import { PublicShell } from "../components/PublicShell";
import { Alert, Button, Card, LinkButton, Loading } from "../components/ui";
import { clearScopedState } from "../lib/storage";
import { homePathFor, useConfig, useMe } from "../state/session";

function ProviderRow({ name, ok, detail }: { name: string; ok: boolean; detail: string }) {
  return (
    <li className="flex items-start justify-between gap-3 py-2">
      <span className="font-semibold">{name}</span>
      <span className={`text-right text-sm ${ok ? "text-brand-800" : "text-stone-700"}`}>
        <span className="font-semibold">{ok ? "Ready" : "Not set up"}</span>
        <span className="block">{detail}</span>
      </span>
    </li>
  );
}

function ProviderStatus({ config }: { config: AppConfig }) {
  const { sms, speech, model, whatsapp } = config.providers;
  return (
    <Card labelledBy="provider-status-title">
      <h2 id="provider-status-title" className="text-lg font-bold">
        Service status
      </h2>
      <ul className="mt-1 divide-y divide-stone-200" data-testid="provider-status">
        <ProviderRow
          name="SMS sign-in"
          ok={sms.configured}
          detail={sms.configured ? sms.label || "Codes are sent by SMS" : sms.label || "Phone sign-in is unavailable"}
        />
        <ProviderRow name="Voice notes" ok={speech.configured} detail={speech.configured ? "Speech recognition available" : "Coming later; forms work now"} />
        <ProviderRow name="Assistant" ok={model.configured} detail={model.configured ? "Interpretation available" : "Not needed for forms"} />
        <ProviderRow name="WhatsApp" ok={whatsapp.configured} detail={whatsapp.configured ? "Connected" : "Optional; the website works without it"} />
      </ul>
      {config.app_env !== "production" ? (
        <p className="mt-2 text-sm text-stone-600">Environment: {config.app_env}</p>
      ) : null}
    </Card>
  );
}

export function Landing() {
  const config = useConfig();
  const me = useMe();
  const queryClient = useQueryClient();
  const navigate = useNavigate();

  const sample = useMutation({
    mutationFn: api.startSample,
    onSuccess: async (data) => {
      queryClient.clear();
      clearScopedState();
      queryClient.setQueryData(queryKeys.me, data);
      const ws = data.memberships.find((m) => m.is_sample) ?? data.memberships[0];
      await navigate(ws ? `/w/${ws.workspace_id}` : "/");
    },
  });

  const smsReady = config.data?.providers.sms.configured ?? false;
  const signedIn = me.data ?? null;

  return (
    <PublicShell wide>
      <div className="grid gap-6 md:grid-cols-[1.2fr_1fr] md:items-start">
        <div className="flex flex-col gap-5">
          <div>
            <h1 className="text-3xl font-bold tracking-tight text-stone-900 sm:text-4xl" tabIndex={-1}>
              TradeScribe
            </h1>
            <p className="mt-2 text-lg text-stone-700">
              Simple, careful bookkeeping for mandi commission agents, munims and brokers. Record lots, parties and money
              with a clear preview before anything is saved.
            </p>
          </div>

          {signedIn && signedIn.memberships.length > 0 ? (
            <Alert tone="info" title={signedIn.user.is_sample ? "You are in a sample session" : "You are signed in"}>
              <LinkButton to={homePathFor(signedIn)} variant="secondary" className="mt-2">
                Continue to {signedIn.memberships.length === 1 ? signedIn.memberships[0]!.workspace_name : "your businesses"}
              </LinkButton>
            </Alert>
          ) : null}

          <Card labelledBy="sample-title" className="border-amber-300">
            <h2 id="sample-title" className="text-xl font-bold">
              Try the sample workspace
            </h2>
            <p className="mt-1 text-stone-700">
              Explore with a fictional business and made-up farmers and buyers. Sample data is kept separate and can never
              see real records. No phone number needed.
            </p>
            {sample.error ? (
              <div className="mt-3">
                <Alert tone="error">{sample.error.message}</Alert>
              </div>
            ) : null}
            <Button
              className="mt-4"
              block
              loading={sample.isPending}
              loadingText="Opening sample…"
              onClick={() => sample.mutate()}
              disabled={config.data ? !config.data.sample_mode_available : false}
            >
              Try the sample workspace
            </Button>
          </Card>

          <Card labelledBy="signin-title">
            <h2 id="signin-title" className="text-xl font-bold">
              Sign in with your phone
            </h2>
            {config.isPending ? (
              <Loading label="Checking sign-in service…" />
            ) : config.isError ? (
              <Alert tone="error">Could not check the sign-in service. {config.error.message}</Alert>
            ) : smsReady ? (
              <>
                <p className="mt-1 text-stone-700">
                  We send a 6-digit code by SMS to verify your number. Then you can set up your business.
                </p>
                <LinkButton to="/login" className="mt-4" block>
                  Sign in with your phone
                </LinkButton>
              </>
            ) : (
              <div className="mt-2">
                <Alert tone="warning" title="Phone sign-in is not available yet" live={false}>
                  SMS sending has not been set up on this server, so real sign-in is switched off. There is no shortcut or
                  test code. You can still try the sample workspace.
                </Alert>
              </div>
            )}
          </Card>
        </div>

        <div className="flex flex-col gap-4">
          {config.data ? <ProviderStatus config={config.data} /> : config.isPending ? <Loading label="Loading service status…" /> : null}
        </div>
      </div>
    </PublicShell>
  );
}
