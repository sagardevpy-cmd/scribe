import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Navigate } from "react-router";
import { isApiError } from "../../api/client";
import { s4api, s4keys, type LinkChallenge } from "../../api/s4";
import { Alert, Button, Card, Loading, PageTitle } from "../../components/ui";
import { formatTime, minutesUntil } from "../../lib/format";
import { useConfig, whatsappEnabledIn } from "../../state/session";
import { useWorkspace } from "../../state/workspace";
import { errorText } from "../dayclose/errors";

function useNow(intervalMs = 15_000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(id);
  }, [intervalMs]);
  return now;
}

export function WhatsAppLinkPage() {
  const ws = useWorkspace();
  const config = useConfig();
  if (config.isPending) return <Loading />;
  if (!whatsappEnabledIn(config.data)) return <Navigate to={ws.path("settings")} replace />;
  return <WhatsAppLink />;
}

function WhatsAppLink() {
  const ws = useWorkspace();
  const config = useConfig();
  const [challenge, setChallenge] = useState<LinkChallenge | null>(null);
  const [notConfigured, setNotConfigured] = useState(false);
  const now = useNow();
  const create = useMutation({
    mutationFn: () => s4api.createLinkChallenge(ws.workspaceId),
    onSuccess: (c) => {
      if (c.channel_configured === false) setNotConfigured(true);
      else setChallenge(c);
    },
    onError: (e) => {
      if (isApiError(e) && (e.code === "whatsapp_not_configured" || e.status === 503)) setNotConfigured(true);
    },
  });

  const identities = useQuery({
    queryKey: s4keys.channelIdentities,
    queryFn: () => s4api.channelIdentities().catch(() => ({ items: [] })),
    enabled: !ws.me.user.is_sample,
  });
  if (config.isPending) return <Loading />;
  const linked = (identities.data?.items ?? []).filter((i) => i.channel === "whatsapp");
  const configured = config.data?.providers.whatsapp?.configured === true && !notConfigured;
  const expired = challenge ? minutesUntil(challenge.expires_at, now) < 0 : false;

  return (
    <>
      <PageTitle sub="Optional. Everything also works on this website.">Connect WhatsApp</PageTitle>
      {linked.length > 0 ? (
        <div className="mb-4">
          <Alert tone="success" live={false} title="WhatsApp linked">
            {linked.map((l) => `${l.phone_masked ?? "Number"}${l.linked_at ? ` since ${formatTime(l.linked_at)}` : ""}`).join(", ")}
          </Alert>
        </div>
      ) : null}
      {ws.me.user.is_sample ? (
        <Alert tone="info" live={false} title="Not available in the sample">
          Sample users cannot connect a real WhatsApp number.
        </Alert>
      ) : !configured ? (
        <Alert tone="warning" live={false} title="WhatsApp is not set up on this TradeScribe server">
          <span data-testid="whatsapp-unconfigured">
            The service's WhatsApp number has not been configured yet, so linking is not available. You can keep using every feature on
            this website.
          </span>
        </Alert>
      ) : (
        <Card>
          <ol className="list-decimal space-y-1 pl-5 text-stone-800">
            <li>Press the button below to get a one-time code.</li>
            <li>From your own phone, send that code as a WhatsApp message to the TradeScribe number shown.</li>
            <li>Once it arrives, that WhatsApp number is linked to you. Your sign-in phone stays the same.</li>
          </ol>
          {challenge && !expired ? (
            <div className="mt-4 rounded-xl border-2 border-brand-700 bg-brand-50 p-4" aria-live="polite">
              <p className="text-sm text-stone-700">Your code (works once)</p>
              <p className="tabular text-4xl font-bold tracking-widest break-all" data-testid="link-code">
                {challenge.code}
              </p>
              {challenge.whatsapp_number ? (
                <p className="mt-2">
                  Send it to <span className="tabular font-semibold">{challenge.whatsapp_number}</span>
                </p>
              ) : null}
              {challenge.instructions ? <p className="mt-1 text-stone-800">{challenge.instructions}</p> : null}
              <p className="mt-2 text-sm font-semibold">Expires at {formatTime(challenge.expires_at)}. Do not share it with anyone.</p>
            </div>
          ) : null}
          {challenge && expired ? (
            <div className="mt-4">
              <Alert tone="warning">That code has expired. Get a new one.</Alert>
            </div>
          ) : null}
          {create.error && !notConfigured ? (
            <div className="mt-4">
              <Alert tone="error">{errorText(create.error)}</Alert>
            </div>
          ) : null}
          <Button className="mt-4" block onClick={() => create.mutate()} loading={create.isPending} loadingText="Creating code…">
            {challenge ? "Get a new code" : "Get my linking code"}
          </Button>
        </Card>
      )}
    </>
  );
}
