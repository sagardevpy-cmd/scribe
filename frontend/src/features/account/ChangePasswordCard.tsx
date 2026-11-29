import { useMutation } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { isApiError } from "../../api/client";
import { api } from "../../api/endpoints";
import { PasswordField } from "../../components/PasswordField";
import { Alert, Button, Card } from "../../components/ui";
import { MIN_PASSWORD_LENGTH } from "../../lib/email";

type Fields = { current?: string; next?: string; confirm?: string };

export function ChangePasswordCard() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [errors, setErrors] = useState<Fields>({});
  const currentRef = useRef<HTMLInputElement>(null);
  const nextRef = useRef<HTMLInputElement>(null);
  const confirmRef = useRef<HTMLInputElement>(null);

  const change = useMutation({
    mutationFn: (v: { current: string; next: string }) => api.changePassword(v.current, v.next),
    onSuccess: () => {
      setCurrent("");
      setNext("");
      setConfirm("");
      setErrors({});
    },
    onError: (error) => {
      if (isApiError(error, "invalid_current_password") || isApiError(error, "invalid_credentials")) {
        setErrors({ current: "Your current password is not correct." });
        currentRef.current?.focus();
      } else if (isApiError(error, "validation_failed")) {
        const f = error.fields;
        const errs: Fields = {};
        if (f["current_password"]) errs.current = f["current_password"];
        if (f["new_password"]) errs.next = f["new_password"];
        setErrors(errs);
        if (errs.current) currentRef.current?.focus();
        else if (errs.next) nextRef.current?.focus();
      }
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    const errs: Fields = {};
    if (!current) errs.current = "Enter your current password.";
    if (!next) errs.next = "Enter a new password.";
    else if (next.length < MIN_PASSWORD_LENGTH) errs.next = `Use at least ${MIN_PASSWORD_LENGTH} characters.`;
    else if (next === current) errs.next = "Choose a password different from your current one.";
    if (!errs.next && confirm !== next) errs.confirm = "The two new passwords do not match.";
    setErrors(errs);
    if (errs.current) return currentRef.current?.focus();
    if (errs.next) return nextRef.current?.focus();
    if (errs.confirm) return confirmRef.current?.focus();
    change.reset();
    change.mutate({ current, next });
  }

  const err = change.error;
  const showGeneric =
    err && !isApiError(err, "invalid_current_password") && !isApiError(err, "invalid_credentials") && !isApiError(err, "validation_failed");

  return (
    <Card className="mt-4" labelledBy="password-title">
      <h2 id="password-title" className="text-lg font-bold">
        Change password
      </h2>
      <p className="text-stone-700">Use at least {MIN_PASSWORD_LENGTH} characters. You stay signed in on this device; other devices are signed out.</p>
      <form onSubmit={submit} noValidate className="mt-3 flex flex-col gap-4" aria-labelledby="password-title">
        <PasswordField
          ref={currentRef}
          id="current-password"
          label="Current password"
          autoComplete="current-password"
          value={current}
          onChange={(e) => setCurrent(e.target.value)}
          error={errors.current}
          showLabel="Show current password"
          hideLabel="Hide current password"
        />
        <PasswordField
          ref={nextRef}
          id="new-password"
          label="New password"
          autoComplete="new-password"
          value={next}
          onChange={(e) => setNext(e.target.value)}
          error={errors.next}
          showLabel="Show new password"
          hideLabel="Hide new password"
        />
        <PasswordField
          ref={confirmRef}
          id="confirm-new-password"
          label="Confirm new password"
          autoComplete="new-password"
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
          error={errors.confirm}
          showLabel="Show confirmed password"
          hideLabel="Hide confirmed password"
        />
        <div aria-live="polite">
          {change.isSuccess ? <Alert tone="success">Your password has been changed.</Alert> : null}
          {showGeneric ? (
            <Alert tone="error">
              {isApiError(err, "rate_limited") ? "Too many attempts. Please wait a few minutes and try again." : err.message}
            </Alert>
          ) : null}
        </div>
        <Button type="submit" loading={change.isPending} loadingText="Changing password…">
          Change password
        </Button>
      </form>
    </Card>
  );
}
