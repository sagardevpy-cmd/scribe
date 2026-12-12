import type { ReactNode } from "react";
import { Link, Navigate } from "react-router";
import { Loading } from "../../components/ui";
import { homePathFor, useMe } from "../../state/session";
import { SiteShell } from "./SiteShell";
import { useSiteLang } from "./useSiteLang";

const INLINE_LINK = "font-semibold text-brand-900 underline underline-offset-4";
const ASIDE_LINK = "font-semibold text-white underline underline-offset-4 hover:text-accent-200";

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
      <div className="relative isolate overflow-hidden px-4 py-8 sm:py-14">
        <div className="absolute -top-40 left-1/2 -z-10 h-80 w-[60rem] max-w-none -translate-x-1/2 rounded-full bg-brand-200/40 blur-3xl" aria-hidden="true" />
        <div className="mx-auto grid max-w-5xl overflow-hidden rounded-sheet border border-line bg-white shadow-float md:grid-cols-[1.1fr_1fr]">
          <div className="p-6 sm:p-10">
            <h1 className="text-3xl font-extrabold tracking-tight text-stone-900 sm:text-[2rem]" tabIndex={-1}>
              {title}
            </h1>
            {sub ? <p className="mt-2 text-stone-600">{sub}</p> : null}
            <div className="mt-7">{children}</div>
            <p className="mt-6 border-t border-line pt-4 text-stone-700">
              {mode === "signup" ? a.haveAccount : a.newHere}{" "}
              <Link to={mode === "signup" ? "/login" : "/signup"} className={`inline-flex min-h-11 items-center ${INLINE_LINK}`}>
                {mode === "signup" ? t.login : a.createAccount}
              </Link>
            </p>
          </div>
          <aside
            aria-label={mode === "signup" ? a.nextTitle : a.loginAsideTitle}
            className="relative isolate flex flex-col overflow-hidden bg-brand-hero p-6 text-white sm:p-10"
          >
            <div className="absolute inset-0 -z-10 bg-mandi-pattern" aria-hidden="true" />
            <div className="absolute -right-16 -bottom-16 -z-10 size-64 rounded-full bg-accent-400/15 blur-3xl" aria-hidden="true" />
            <span className="mb-6 flex size-12 items-center justify-center rounded-2xl bg-white/10 text-accent-300 ring-1 ring-white/20" aria-hidden="true">
              <svg viewBox="0 0 24 24" className="size-6" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3" />
              </svg>
            </span>
            {mode === "signup" ? (
              <>
                <h2 className="text-xl font-bold text-white">{a.nextTitle}</h2>
                <ol className="mt-5 flex flex-col gap-4">
                  {a.nextSteps.map((s, i) => (
                    <li key={s} className="flex items-start gap-3">
                      <span
                        className="flex size-9 shrink-0 items-center justify-center rounded-full bg-accent-400 font-bold text-brand-950 shadow-md"
                        aria-hidden="true"
                      >
                        {i + 1}
                      </span>
                      <span className="pt-1.5 text-brand-50">{s}</span>
                    </li>
                  ))}
                </ol>
                <p className="mt-6 text-sm text-brand-100">{a.nextNote}</p>
              </>
            ) : (
              <>
                <h2 className="text-xl font-bold text-white">{a.loginAsideTitle}</h2>
                <p className="mt-3 text-brand-50">{a.loginAsideBody}</p>
              </>
            )}
            {mode === "login" ? (
              <ul className="mt-8 flex flex-wrap gap-2">
                {t.heroNote.split(" · ").map((note) => (
                  <li
                    key={note}
                    className="inline-flex items-center gap-1.5 rounded-full bg-white/10 px-3 py-1.5 text-sm font-medium text-white ring-1 ring-white/15"
                  >
                    <svg
                      viewBox="0 0 24 24"
                      className="size-4 shrink-0 text-accent-300"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="3"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      aria-hidden="true"
                    >
                      <path d="M5 12l5 5L20 7" />
                    </svg>
                    {note}
                  </li>
                ))}
              </ul>
            ) : null}
            <div className="mt-auto hidden pt-10 lg:block" aria-hidden="true">
              <div className="rotate-[-1.5deg] rounded-2xl bg-white p-4 text-stone-900 shadow-float ring-1 ring-white/30">
                <p className="text-xs font-semibold text-stone-600">“{t.mock.voice}”</p>
                <div className="mt-3 flex items-center gap-2">
                  <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-brand-600 text-white">
                    <svg viewBox="0 0 24 24" className="size-3.5" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round">
                      <path d="M5 12l5 5L20 7" />
                    </svg>
                  </span>
                  <span className="text-sm font-bold text-brand-800">{t.mock.draft}</span>
                </div>
                <p className="mt-1.5 text-lg font-extrabold tabular-nums">{t.mock.line}</p>
                <p className="text-xs text-stone-600">{t.mock.who}</p>
              </div>
            </div>
            <p className="mt-auto pt-8 text-sm text-brand-100 lg:mt-0">
              {a.agreeBefore}{" "}
              <Link to="/terms" className={ASIDE_LINK}>
                {a.terms}
              </Link>{" "}
              {a.and}{" "}
              <Link to="/privacy" className={ASIDE_LINK}>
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
