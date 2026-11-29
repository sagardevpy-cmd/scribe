import type { ReactNode } from "react";
import { Link, Navigate } from "react-router";
import { Loading } from "../../components/ui";
import { homePathFor, useMe } from "../../state/session";
import { SiteShell } from "./SiteShell";
import { useSiteLang } from "./useSiteLang";

const INLINE_LINK = "font-semibold text-brand-900 underline underline-offset-4";

export function AuthShell({
  mode,
  title,
  sub,
  children,
  redirectSignedIn = true,
}: {
  mode: "login" | "signup";
  title: string;
  sub?: string | undefined;
  children: ReactNode;
  /** Off while a verification is completing, so the post-verify navigation (incl. invite return paths) wins. */
  redirectSignedIn?: boolean;
}) {
  const { t } = useSiteLang();
  const a = t.auth;
  const me = useMe();
  if (me.isPending && redirectSignedIn) {
    return (
      <SiteShell>
        <div className="mx-auto max-w-5xl px-4 py-16">
          <Loading label="…" />
        </div>
      </SiteShell>
    );
  }
  const signedIn = me.data ?? null;
  if (redirectSignedIn && signedIn && !signedIn.user.is_sample) return <Navigate to={homePathFor(signedIn)} replace />;

  return (
    <SiteShell>
      <div className="bg-gradient-to-b from-brand-50 to-white px-4 py-10 sm:py-16">
        <div className="mx-auto grid max-w-5xl items-start gap-10 md:grid-cols-[1fr_1fr]">
          <div className="rounded-3xl border border-stone-200 bg-white p-6 shadow-sm sm:p-8">
            <h1 className="text-3xl font-bold tracking-tight text-stone-900" tabIndex={-1}>
              {title}
            </h1>
            {sub ? <p className="mt-2 text-stone-600">{sub}</p> : null}
            <div className="mt-6">{children}</div>
            <p className="mt-6 border-t border-stone-200 pt-4 text-stone-700">
              {mode === "signup" ? a.haveAccount : a.newHere}{" "}
              <Link to={mode === "signup" ? "/login" : "/signup"} className={`inline-flex min-h-11 items-center ${INLINE_LINK}`}>
                {mode === "signup" ? t.login : a.createAccount}
              </Link>
            </p>
          </div>
          <aside aria-label={mode === "signup" ? a.nextTitle : a.loginAsideTitle} className="md:pt-6">
            {mode === "signup" ? (
              <>
                <h2 className="text-xl font-bold text-stone-900">{a.nextTitle}</h2>
                <ol className="mt-4 flex flex-col gap-4">
                  {a.nextSteps.map((s, i) => (
                    <li key={s} className="flex items-start gap-3">
                      <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-brand-800 font-bold text-white" aria-hidden="true">
                        {i + 1}
                      </span>
                      <span className="pt-1.5 text-stone-700">{s}</span>
                    </li>
                  ))}
                </ol>
                <p className="mt-6 text-sm text-stone-600">{a.nextNote}</p>
              </>
            ) : (
              <>
                <h2 className="text-xl font-bold text-stone-900">{a.loginAsideTitle}</h2>
                <p className="mt-3 text-stone-700">{a.loginAsideBody}</p>
              </>
            )}
            <p className="mt-6 text-sm text-stone-600">
              {a.agreeBefore}{" "}
              <Link to="/terms" className={INLINE_LINK}>
                {a.terms}
              </Link>{" "}
              {a.and}{" "}
              <Link to="/privacy" className={INLINE_LINK}>
                {a.privacy}
              </Link>
              .
            </p>
          </aside>
        </div>
      </div>
    </SiteShell>
  );
}
