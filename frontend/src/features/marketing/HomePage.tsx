import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link, useNavigate } from "react-router";
import { api, queryKeys } from "../../api/endpoints";
import { Alert } from "../../components/ui";
import { clearScopedState } from "../../lib/storage";
import { useConfig } from "../../state/session";
import { NATIVE_LANGUAGES } from "./copy";
import { PhoneMockup } from "./PhoneMockup";
import { SiteShell } from "./SiteShell";
import { useSiteLang } from "./useSiteLang";

const PRIMARY = "inline-flex min-h-12 items-center justify-center rounded-xl bg-brand-800 px-6 text-lg font-semibold text-white shadow-sm hover:bg-brand-900";
const SECONDARY =
  "inline-flex min-h-12 items-center justify-center rounded-xl border-2 border-brand-800 bg-white px-6 text-lg font-semibold text-brand-900 hover:bg-brand-50 disabled:cursor-not-allowed disabled:border-stone-300 disabled:text-stone-500";

const FEATURE_ICONS = [
  "M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3",
  "M4 7h16v12H4zM4 7l3-3h10l3 3M9 11h6",
  "M3 7h18v10H3zM7 12h.01M17 12h.01M12 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z",
  "M19 5L5 19M7 7h.01M17 17h.01",
  "M12 3v18M7 8h7.5a2.5 2.5 0 0 1 0 5H9a2.5 2.5 0 0 0 0 5h8",
  "M7 3h7l5 5v13H7zM14 3v5h5M10 13h6M10 17h6",
  "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM2 21v-1a6 6 0 0 1 12 0v1M17 11a3 3 0 1 0 0-6M22 21v-1a5 5 0 0 0-4-4.9",
  "M12 8v4l3 2M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z",
  "M8 2h8a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2zM11 18h2",
  "M21 11.5a8.4 8.4 0 0 1-12.4 7.4L3 21l2.1-5.6A8.4 8.4 0 1 1 21 11.5z",
];

function Icon({ d }: { d: string }) {
  return (
    <svg viewBox="0 0 24 24" className="size-6" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={d} />
    </svg>
  );
}

function Section({ id, title, sub, children, tone = "white" }: { id: string; title: string; sub?: string; children: ReactNode; tone?: "white" | "tint" }) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className={`scroll-mt-20 px-4 py-16 sm:py-20 ${tone === "tint" ? "bg-stone-50" : "bg-white"}`}>
      <div className="mx-auto max-w-6xl">
        <h2 id={`${id}-title`} className="text-3xl font-bold tracking-tight text-stone-900 sm:text-4xl">
          {title}
        </h2>
        {sub ? <p className="mt-3 max-w-2xl text-lg text-stone-600">{sub}</p> : null}
        <div className="mt-10">{children}</div>
      </div>
    </section>
  );
}

export function HomePage() {
  const { t, lang } = useSiteLang();
  const config = useConfig();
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
  const sampleAvailable = config.data ? config.data.sample_mode_available : true;

  return (
    <SiteShell>
      <section aria-labelledby="hero-title" className="relative overflow-hidden bg-gradient-to-b from-brand-50 to-white px-4 pt-12 pb-16 sm:pt-20">
        <div className="mx-auto grid max-w-6xl items-center gap-12 lg:grid-cols-[1.15fr_1fr]">
          <div>
            <p className="inline-flex rounded-full bg-white px-3 py-1 text-sm font-semibold text-brand-800 shadow-sm ring-1 ring-brand-200">{t.heroKicker}</p>
            <h1 id="hero-title" className="mt-5 text-4xl leading-tight font-bold tracking-tight text-stone-900 sm:text-5xl lg:text-6xl" tabIndex={-1}>
              {t.heroTitle}
            </h1>
            <p className="mt-3 text-xl font-semibold text-accent-700" lang={lang === "hi" ? "en" : "hi-Latn"}>
              {t.heroTagline}
            </p>
            <p className="mt-5 max-w-xl text-lg text-stone-700">{t.heroSub}</p>
            <div className="mt-8 flex flex-col gap-3 sm:flex-row">
              <Link to="/signup" className={PRIMARY} data-testid="hero-start">
                {t.startFree}
              </Link>
              <Link to="/login" className={SECONDARY} data-testid="hero-login">
                {t.login}
              </Link>
            </div>
            {sampleAvailable ? (
              <p className="mt-4 text-stone-700">
                <button
                  type="button"
                  onClick={() => sample.mutate()}
                  disabled={sample.isPending}
                  aria-busy={sample.isPending || undefined}
                  className="inline-flex min-h-11 items-center font-semibold text-brand-800 underline underline-offset-4 hover:text-brand-900 disabled:text-stone-500"
                  data-testid="explore-sample"
                >
                  {t.exploreSample}
                </button>
                <span className="block text-sm text-stone-600">{t.sampleNote}</span>
              </p>
            ) : null}
            {sample.error ? (
              <div className="mt-3 max-w-xl">
                <Alert tone="error">{sample.error.message}</Alert>
              </div>
            ) : null}
            <p className="mt-6 text-sm font-medium text-stone-700">{t.heroNote}</p>
          </div>
          <PhoneMockup t={t} />
        </div>
      </section>

      <Section id="how" title={t.howTitle} sub={t.howSub}>
        <ol className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {t.steps.map((s, i) => (
            <li key={s.title} className="relative rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
              <span className="flex size-10 items-center justify-center rounded-full bg-brand-800 text-lg font-bold text-white" aria-hidden="true">
                {i + 1}
              </span>
              <h3 className="mt-4 text-xl font-bold text-stone-900">{s.title}</h3>
              <p className="mt-2 text-stone-600">{s.body}</p>
            </li>
          ))}
        </ol>
      </Section>

      <Section id="features" title={t.featuresTitle} sub={t.featuresSub} tone="tint">
        <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {t.features.map((f, i) => (
            <li key={f.title} className="rounded-2xl border border-stone-200 bg-white p-6">
              <span className="flex size-11 items-center justify-center rounded-xl bg-brand-50 text-brand-800 ring-1 ring-brand-100">
                <Icon d={FEATURE_ICONS[i] ?? FEATURE_ICONS[0]!} />
              </span>
              <h3 className="mt-4 text-lg font-bold text-stone-900">{f.title}</h3>
              <p className="mt-1 text-stone-600">{f.body}</p>
            </li>
          ))}
        </ul>
      </Section>

      <Section id="built-for" title={t.builtTitle}>
        <ul className="grid gap-4 md:grid-cols-3">
          {t.built.map((b) => (
            <li key={b.title} className="rounded-2xl bg-brand-900 p-6 text-white">
              <h3 className="text-xl font-bold">{b.title}</h3>
              <p className="mt-2 text-brand-100">{b.body}</p>
            </li>
          ))}
        </ul>
      </Section>

      <Section id="languages" title={t.langTitle} sub={t.langSub} tone="tint">
        <ul className="flex flex-wrap gap-3" data-testid="language-strip">
          {NATIVE_LANGUAGES.map((l) => (
            <li key={l.code} lang={l.code} className="rounded-2xl border border-stone-200 bg-white px-5 py-3 text-2xl font-bold text-stone-900">
              {l.native}
              {l.code !== "en" ? (
                <span lang="en" className="ml-2 text-sm font-medium text-stone-600">
                  {l.english}
                </span>
              ) : null}
            </li>
          ))}
        </ul>
      </Section>

      <Section id="trust" title={t.trustTitle}>
        <ul className="grid gap-4 md:grid-cols-3">
          {t.trust.map((x) => (
            <li key={x.title} className="rounded-2xl border-l-4 border-brand-700 bg-brand-50 p-6">
              <h3 className="text-lg font-bold text-stone-900">{x.title}</h3>
              <p className="mt-2 text-stone-700">{x.body}</p>
            </li>
          ))}
        </ul>
      </Section>

      <Section id="faq" title={t.faqTitle} tone="tint">
        <div className="mx-auto flex max-w-3xl flex-col gap-3">
          {t.faq.map((f) => (
            <details key={f.q} className="group rounded-2xl border border-stone-200 bg-white px-5 open:shadow-sm">
              <summary className="flex min-h-14 cursor-pointer list-none items-center justify-between gap-4 py-3 text-lg font-semibold text-stone-900">
                {f.q}
                <span className="text-2xl text-brand-800 transition-transform group-open:rotate-45" aria-hidden="true">
                  +
                </span>
              </summary>
              <p className="pb-5 text-stone-700">{f.a}</p>
            </details>
          ))}
        </div>
      </Section>

      <section aria-labelledby="cta-title" className="bg-brand-800 px-4 py-16">
        <div className="mx-auto flex max-w-4xl flex-col items-center text-center">
          <h2 id="cta-title" className="text-3xl font-bold text-white sm:text-4xl">
            {t.ctaTitle}
          </h2>
          <p className="mt-3 max-w-2xl text-lg text-brand-100">{t.ctaSub}</p>
          <div className="mt-8 flex w-full flex-col justify-center gap-3 sm:w-auto sm:flex-row">
            <Link to="/signup" className="inline-flex min-h-12 items-center justify-center rounded-xl bg-white px-6 text-lg font-semibold text-brand-900 hover:bg-brand-50">
              {t.startFree}
            </Link>
            <Link to="/login" className="inline-flex min-h-12 items-center justify-center rounded-xl border-2 border-white px-6 text-lg font-semibold text-white hover:bg-white/10">
              {t.login}
            </Link>
          </div>
        </div>
      </section>
    </SiteShell>
  );
}
