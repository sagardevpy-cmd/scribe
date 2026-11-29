import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router";
import { isApiError } from "../api/client";
import { api, queryKeys } from "../api/endpoints";
import type { OtpChallenge } from "../api/types";
import { PublicShell } from "../components/PublicShell";
import { Alert, Button, LinkButton, Loading, PageTitle, TextField } from "../components/ui";
import { isOtpCode, normalisePhone } from "../lib/phone";
import { clearScopedState, returnTo } from "../lib/storage";
import { homePathFor, useConfig } from "../state/session";

function secondsUntil(ts: string | undefined, now: number): number {
  if (!ts) return 0;
  const t = new Date(ts).getTime();
  return Number.isNaN(t) ? 0 : Math.max(0, Math.ceil((t - now) / 1000));
}

function requestErrorMessage(error: unknown): string {
  if (isApiError(error, "provider_unavailable")) return "SMS sending is not available right now, so we cannot send a code. Please try later.";
  if (isApiError(error, "rate_limited")) return "Too many code requests. Please wait a while before trying again.";
  if (isApiError(error, "validation_failed")) return error.fields["phone"] ?? "That phone number does not look right.";
  return error instanceof Error ? error.message : "Could not send the code.";
}

export function Login() {
  const config = useConfig();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [countryCode, setCountryCode] = useState("+91");
  const [number, setNumber] = useState("");
  const [phoneError, setPhoneError] = useState<string>();
  const [phone, setPhone] = useState<string>();
  const [challenge, setChallenge] = useState<OtpChallenge>();
  const [code, setCode] = useState("");
  const [codeError, setCodeError] = useState<string>();
  const [now, setNow] = useState(() => Date.now());
  const codeRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!challenge) return;
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [challenge]);

  useEffect(() => {
    if (challenge) codeRef.current?.focus();
  }, [challenge]);

  const request = useMutation({
    mutationFn: (e164: string) => api.requestOtp(e164),
    onSuccess: (data, e164) => {
      setPhone(e164);
      setChallenge(data);
      setCode("");
      setCodeError(undefined);
      setNow(Date.now());
    },
  });

  const verify = useMutation({
    mutationFn: (vars: { challengeId: string; code: string }) => api.verifyOtp(vars.challengeId, vars.code),
    onSuccess: async (me) => {
      const target = returnTo.take();
      queryClient.clear();
      clearScopedState();
      queryClient.setQueryData(queryKeys.me, me);
      await navigate(target ?? homePathFor(me), { replace: true });
    },
    onError: (error) => {
      if (isApiError(error, "otp_invalid")) {
        setCodeError("That code did not work. Check the SMS and try again, or ask for a new code.");
      } else if (isApiError(error, "rate_limited")) {
        setCodeError("Too many tries. Please wait and ask for a new code.");
      } else {
        setCodeError(error.message);
      }
      codeRef.current?.focus();
    },
  });

  function submitPhone(e: FormEvent) {
    e.preventDefault();
    const result = normalisePhone(countryCode, number);
    if (!result.ok) {
      setPhoneError(result.error);
      return;
    }
    setPhoneError(undefined);
    request.mutate(result.e164);
  }

  function submitCode(e: FormEvent) {
    e.preventDefault();
    if (!challenge) return;
    const clean = code.replace(/\s/g, "");
    if (!isOtpCode(clean)) {
      setCodeError("Enter the 6-digit code from the SMS.");
      codeRef.current?.focus();
      return;
    }
    setCodeError(undefined);
    verify.mutate({ challengeId: challenge.challenge_id, code: clean });
  }

  if (config.isPending) {
    return (
      <PublicShell>
        <PageTitle>Sign in</PageTitle>
        <Loading />
      </PublicShell>
    );
  }

  if (config.data && !config.data.providers.sms.configured) {
    return (
      <PublicShell>
        <PageTitle>Sign in</PageTitle>
        <Alert tone="warning" title="Phone sign-in is not available yet" live={false}>
          SMS sending has not been set up on this server, so we cannot verify phone numbers. Real sign-in stays off until
          SMS is configured. There is no test code or bypass.
        </Alert>
        <LinkButton to="/" variant="secondary" className="mt-4">
          Back to the start page
        </LinkButton>
      </PublicShell>
    );
  }

  const resendIn = secondsUntil(challenge?.resend_available_at, now);
  const masked = phone ? `${phone.slice(0, 3)} ${"•".repeat(Math.max(0, phone.length - 7))}${phone.slice(-4)}` : "";

  return (
    <PublicShell>
      <PageTitle sub={challenge ? undefined : "We will send a 6-digit code by SMS to check it is your phone."}>
        {challenge ? "Enter the code" : "Sign in with your phone"}
      </PageTitle>

      {!challenge ? (
        <form onSubmit={submitPhone} noValidate className="flex flex-col gap-4">
          <div className="grid grid-cols-[6.5rem_1fr] gap-3">
            <TextField
              label="Country code"
              id="country-code"
              value={countryCode}
              onChange={(e) => setCountryCode(e.target.value)}
              inputMode="tel"
              autoComplete="tel-country-code"
              maxLength={4}
            />
            <TextField
              label="Mobile number"
              id="phone"
              value={number}
              onChange={(e) => setNumber(e.target.value)}
              inputMode="tel"
              type="tel"
              autoComplete="tel-national"
              placeholder="98123 45678"
              error={phoneError}
            />
          </div>
          {request.error ? <Alert tone="error">{requestErrorMessage(request.error)}</Alert> : null}
          <Button type="submit" block loading={request.isPending} loadingText="Sending code…">
            Send code
          </Button>
        </form>
      ) : (
        <form onSubmit={submitCode} noValidate className="flex flex-col gap-4">
          <p className="text-stone-700">
            We sent a code to <span className="font-semibold tabular">{masked}</span>. It is valid for 10 minutes.
          </p>
          <TextField
            ref={codeRef}
            label="6-digit code"
            id="otp"
            value={code}
            onChange={(e) => setCode(e.target.value.replace(/[^\d]/g, "").slice(0, 6))}
            inputMode="numeric"
            autoComplete="one-time-code"
            pattern="[0-9]*"
            maxLength={6}
            className="tracking-[0.4em] tabular text-2xl"
            error={codeError}
          />
          <Button type="submit" block loading={verify.isPending} loadingText="Checking…">
            Verify and continue
          </Button>
          {request.error ? <Alert tone="error">{requestErrorMessage(request.error)}</Alert> : null}
          <div className="flex flex-wrap items-center gap-3">
            <Button
              variant="secondary"
              disabled={resendIn > 0 || request.isPending}
              onClick={() => phone && request.mutate(phone)}
              aria-describedby="resend-status"
            >
              Send a new code
            </Button>
            <span id="resend-status" className="text-sm text-stone-700">
              {resendIn > 0 ? `You can ask for a new code in ${resendIn} s.` : null}
            </span>
            <span className="text-sm text-stone-700" aria-live="polite">
              {resendIn === 0 ? "You can ask for a new code now." : ""}
            </span>
          </div>
          <Button
            variant="ghost"
            onClick={() => {
              setChallenge(undefined);
              setCode("");
              setCodeError(undefined);
              request.reset();
            }}
          >
            Use a different number
          </Button>
        </form>
      )}
    </PublicShell>
  );
}
