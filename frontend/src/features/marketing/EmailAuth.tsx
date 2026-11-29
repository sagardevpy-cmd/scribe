import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { isApiError } from "../../api/client";
import { api, queryKeys } from "../../api/endpoints";
import type { Me } from "../../api/types";
import { PasswordField } from "../../components/PasswordField";
import { Alert, Button, TextField } from "../../components/ui";
import { isEmail, MIN_PASSWORD_LENGTH, normaliseEmail } from "../../lib/email";
import { clearScopedState, returnTo } from "../../lib/storage";
import { homePathFor } from "../../state/session";
import { AuthShell } from "./AuthShell";
import { useSiteLang } from "./useSiteLang";

const INLINE_LINK = "font-semibold underline underline-offset-4";

type Fields = { name?: string; email?: string; password?: string; confirm?: string };
type Vars = { email: string; password: string; name: string };

export function EmailAuth({ mode }: { mode: "login" | "signup" }) {
  const { t } = useSiteLang();
  const a = t.auth;
  const signup = mode === "signup";
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<Fields>({});
  const emailRef = useRef<HTMLInputElement>(null);
  const passwordRef = useRef<HTMLInputElement>(null);
  const confirmRef = useRef<HTMLInputElement>(null);

  const submit = useMutation({
    mutationFn: (v: Vars): Promise<Me> =>
      signup ? api.signup({ email: v.email, password: v.password, ...(v.name ? { display_name: v.name } : {}) }) : api.login(v.email, v.password),
    onSuccess: async (me) => {
      const target = returnTo.take();
      queryClient.clear();
      clearScopedState();
      queryClient.setQueryData(queryKeys.me, me);
      await navigate(target ?? homePathFor(me), { replace: true });
    },
    onError: (error) => {
      if (isApiError(error, "validation_failed")) {
        const f = error.fields;
        const next: Fields = {};
        if (f["email"]) next.email = f["email"];
        if (f["password"]) next.password = f["password"];
        if (f["display_name"]) next.name = f["display_name"];
        setErrors(next);
        if (next.email) emailRef.current?.focus();
        else if (next.password) passwordRef.current?.focus();
      } else if (isApiError(error, "invalid_credentials")) {
        setPassword("");
        passwordRef.current?.focus();
      }
    },
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    const errs: Fields = {};
    const cleanEmail = normaliseEmail(email);
    if (!cleanEmail) errs.email = a.errEmailRequired;
    else if (!isEmail(cleanEmail)) errs.email = a.errEmail;
    if (!password) errs.password = a.errPasswordRequired;
    else if (signup && password.length < MIN_PASSWORD_LENGTH) errs.password = a.errPasswordShort;
    if (signup && !errs.password && confirm !== password) errs.confirm = a.errPasswordMatch;
    setErrors(errs);
    if (errs.email) return emailRef.current?.focus();
    if (errs.password) return passwordRef.current?.focus();
    if (errs.confirm) return confirmRef.current?.focus();
    submit.reset();
    submit.mutate({ email: cleanEmail, password, name: name.trim() });
  }

  const err = submit.error;
  let formError = null;
  if (err && !isApiError(err, "validation_failed")) {
    if (isApiError(err, "email_taken")) {
      formError = (
        <Alert tone="error">
          {a.errTaken}{" "}
          <Link to="/login" className={INLINE_LINK}>
            {a.errTakenLink}
          </Link>
          .
        </Alert>
      );
    } else if (isApiError(err, "invalid_credentials") || (!signup && isApiError(err) && err.status === 401)) {
      formError = <Alert tone="error">{a.errInvalid}</Alert>;
    } else if (isApiError(err, "rate_limited") || (isApiError(err) && err.status === 429)) {
      formError = <Alert tone="error">{a.errTooMany}</Alert>;
    } else {
      formError = <Alert tone="error">{err.message || a.errGeneric}</Alert>;
    }
  }

  const pwLabels = { showText: a.show, hideText: a.hide, showLabel: a.showPasswordLabel, hideLabel: a.hidePasswordLabel };

  return (
    <AuthShell
      mode={mode}
      redirectSignedIn={!submit.isPending && !submit.isSuccess}
      title={signup ? a.signupTitle : a.loginTitle}
      sub={signup ? a.signupSub : a.loginSub}
    >
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4" aria-label={signup ? a.signupTitle : a.loginTitle}>
        {signup ? (
          <TextField
            id="name"
            label={a.name}
            value={name}
            onChange={(e) => setName(e.target.value)}
            autoComplete="name"
            maxLength={80}
            error={errors.name}
          />
        ) : null}
        <TextField
          ref={emailRef}
          id="email"
          label={a.email}
          type="email"
          inputMode="email"
          autoComplete={signup ? "email" : "username"}
          autoCapitalize="none"
          spellCheck={false}
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          placeholder="name@example.com"
          error={errors.email}
        />
        <PasswordField
          ref={passwordRef}
          id="password"
          label={signup ? a.newPassword : a.password}
          hint={signup ? a.passwordHint : undefined}
          autoComplete={signup ? "new-password" : "current-password"}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          error={errors.password}
          {...pwLabels}
        />
        {signup ? (
          <PasswordField
            ref={confirmRef}
            id="confirm-password"
            label={a.confirmPassword}
            autoComplete="new-password"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            error={errors.confirm}
            {...pwLabels}
          />
        ) : null}
        {formError}
        <Button type="submit" block loading={submit.isPending} loadingText={signup ? a.signingUp : a.loggingIn}>
          {signup ? a.signupSubmit : a.loginSubmit}
        </Button>
        {!signup ? (
          <p className="text-stone-700">
            {a.forgotBefore}{" "}
            <Link to="/contact" className={`inline-flex min-h-11 items-center text-brand-900 ${INLINE_LINK}`}>
              {a.forgotLink}
            </Link>
          </p>
        ) : null}
      </form>
    </AuthShell>
  );
}
