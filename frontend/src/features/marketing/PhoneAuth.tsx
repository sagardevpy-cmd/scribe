import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { isApiError } from "../../api/client";
import { api, queryKeys } from "../../api/endpoints";
import type { OtpChallenge } from "../../api/types";
import { Alert, Button, Loading, TextField } from "../../components/ui";
import { isOtpCode, normalisePhone } from "../../lib/phone";
import { clearScopedState, returnTo } from "../../lib/storage";
import { homePathFor, useConfig } from "../../state/session";
import { AuthShell } from "./AuthShell";
import type { SiteCopy } from "./copy";
import { useSiteLang } from "./useSiteLang";

function secondsUntil(ts: string | undefined, now: number): number {
  if (!ts) return 0;
  const t = new Date(ts).getTime();
  return Number.isNaN(t) ? 0 : Math.max(0, Math.ceil((t - now) / 1000));
}

function requestErrorMessage(error: unknown, a: SiteCopy["auth"]): string {
  if (isApiError(error, "provider_unavailable") || isApiError(error, "not_configured") || (isApiError(error) && error.status >= 500))
    return a.errSend;
  if (isApiError(error, "rate_limited")) return a.errTooMany;
  if (isApiError(error, "validation_failed")) return error.fields["phone"] ?? a.errPhone;
  return error instanceof Error ? error.message : a.errGeneric;
}

export function PhoneAuth({ mode }: { mode: "login" | "signup" }) {
  const { t } = useSiteLang();
  const a = t.auth;
  const title = mode === "signup" ? a.signupTitle : a.loginTitle;
  const sub =
    mode === "signup"
      ? a.signupSub
      : a.loginSub;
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
        setCodeError(a.errCode);
      } else if (isApiError(error, "rate_limited")) {
        setCodeError(a.errCodeTries);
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
      setCodeError(a.errCodeFormat);
      codeRef.current?.focus();
      return;
    }
    setCodeError(undefined);
    verify.mutate({ challengeId: challenge.challenge_id, code: clean });
  }

  if (config.isPending) {
    return (
      <AuthShell mode={mode} redirectSignedIn={!verify.isPending && !verify.isSuccess} title={title}>
        <Loading />
      </AuthShell>
    );
  }

  if (config.data && !config.data.providers.sms.configured) {
    return (
      <AuthShell mode={mode} redirectSignedIn={!verify.isPending && !verify.isSuccess} title={title}>
        <Alert tone="warning" title={a.unavailableTitle} live={false}>
          {a.unavailableBody}
        </Alert>
        <Link to="/" className="mt-4 inline-flex min-h-11 items-center font-semibold text-brand-900 underline underline-offset-4">
          {a.backHome}
        </Link>
      </AuthShell>
    );
  }

  const resendIn = secondsUntil(challenge?.resend_available_at, now);
  const masked = phone ? `${phone.slice(0, 3)} ${"•".repeat(Math.max(0, phone.length - 7))}${phone.slice(-4)}` : "";

  return (
    <AuthShell mode={mode} redirectSignedIn={!verify.isPending && !verify.isSuccess} title={challenge ? a.codeTitle : title} sub={challenge ? undefined : sub}>

      {!challenge ? (
        <form onSubmit={submitPhone} noValidate className="flex flex-col gap-4">
          <div className="grid grid-cols-[6.5rem_1fr] gap-3">
            <TextField
              label={a.countryCode}
              id="country-code"
              value={countryCode}
              onChange={(e) => setCountryCode(e.target.value)}
              inputMode="tel"
              autoComplete="tel-country-code"
              maxLength={4}
            />
            <TextField
              label={a.mobile}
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
          {request.error ? <Alert tone="error">{requestErrorMessage(request.error, a)}</Alert> : null}
          <Button type="submit" block loading={request.isPending} loadingText={a.sending}>
            {a.sendCode}
          </Button>
        </form>
      ) : (
        <form onSubmit={submitCode} noValidate className="flex flex-col gap-4">
          <p className="text-stone-700">
            {a.sentTo} <span className="font-semibold tabular">{masked}</span>. {a.validFor}
          </p>
          <TextField
            ref={codeRef}
            label={a.code}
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
          <Button type="submit" block loading={verify.isPending} loadingText={a.checking}>
            {a.verify}
          </Button>
          {request.error ? <Alert tone="error">{requestErrorMessage(request.error, a)}</Alert> : null}
          <div className="flex flex-wrap items-center gap-3">
            <Button
              variant="secondary"
              disabled={resendIn > 0 || request.isPending}
              onClick={() => phone && request.mutate(phone)}
              aria-describedby="resend-status"
            >
              {a.resend}
            </Button>
            <span id="resend-status" className="text-sm text-stone-700">
              {resendIn > 0 ? a.resendIn.replace("{s}", String(resendIn)) : null}
            </span>
            <span className="text-sm text-stone-700" aria-live="polite">
              {resendIn === 0 ? a.resendNow : ""}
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
            {a.otherNumber}
          </Button>
        </form>
      )}
    </AuthShell>
  );
}
