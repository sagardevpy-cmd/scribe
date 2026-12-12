import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link, useNavigate } from "react-router";
import { api, queryKeys } from "../../api/endpoints";
import { Alert } from "../../components/ui";
import { clearScopedState } from "../../lib/storage";
import { InstallAppButton } from "../../pwa/InstallAppButton";
import { useConfig } from "../../state/session";
import { NATIVE_LANGUAGES } from "./copy";
import { PhoneMockup } from "./PhoneMockup";
import { Reveal } from "./Reveal";
import { SiteShell } from "./SiteShell";
import { useSiteLang } from "./useSiteLang";

const PRIMARY =
  "press inline-flex min-h-13 items-center justify-center gap-2 rounded-control bg-gradient-to-b from-accent-300 to-accent-400 px-7 text-lg font-bold text-brand-950 shadow-[0_10px_30px_-10px_rgb(251_159_36/0.7)] hover:from-accent-200 hover:to-accent-300 focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-white";
const SECONDARY =
  "press inline-flex min-h-13 items-center justify-center rounded-control border border-white/35 bg-white/10 px-7 text-lg font-semibold text-white backdrop-blur hover:bg-white/20 focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-white";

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

function Icon({ d, className = "size-6" }: { d: string; className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      className={className}
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={d} />
    </svg>
  );
}

function Section({ id, title, sub, children, tone = "white" }: { id: string; title: string; sub?: string; children: ReactNode; tone?: "white" | "tint" }) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className={`scroll-mt-20 px-4 py-16 sm:py-24 ${tone === "tint" ? "bg-surface-muted" : "bg-white"}`}>
      <div className="mx-auto max-w-6xl">
        <Reveal>
          <span className="block h-1 w-10 rounded-full bg-gradient-to-r from-brand-600 to-accent-400" aria-hidden="true" />
          <h2 id={`${id}-title`} className="mt-4 text-3xl font-bold tracking-tight text-stone-900 sm:text-4xl">
            {title}
          </h2>
          {sub ? <p className="mt-3 max-w-2xl text-lg text-stone-600">{sub}</p> : null}
        </Reveal>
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
      <section aria-labelledby="hero-title" className="relative isolate overflow-hidden bg-brand-hero px-4 pt-12 pb-20 text-white sm:pt-16 sm:pb-24">
        <div className="absolute inset-0 -z-10 bg-mandi-pattern [mask-image:linear-gradient(to_bottom,black,transparent_85%)]" aria-hidden="true" />
        <div className="absolute -top-32 -left-24 -z-10 size-96 rounded-full bg-brand-400/25 blur-3xl" aria-hidden="true" />
        <div className="absolute -right-20 bottom-0 -z-10 size-80 rounded-full bg-accent-400/10 blur-3xl" aria-hidden="true" />
        <div className="mx-auto grid max-w-6xl items-center gap-14 lg:grid-cols-[1.15fr_1fr]">
          <div>
            <p className="inline-flex items-center gap-2 rounded-full bg-white/10 px-3 py-1.5 text-sm font-semibold text-white ring-1 ring-white/20 backdrop-blur">
              <span className="size-2 shrink-0 rounded-full bg-accent-400 shadow-[0_0_0_4px_rgb(251_159_36/0.25)]" aria-hidden="true" />
              {t.heroKicker}
            </p>
            <h1 id="hero-title" className="mt-6 text-[2.5rem] leading-[1.1] font-extrabold tracking-tight text-white sm:text-6xl" tabIndex={-1}>
              {t.heroTitle}
            </h1>
            <p className="mt-4 text-xl font-bold text-accent-300 sm:text-2xl" lang={lang === "hi" ? "en" : "hi-Latn"}>
              {t.heroTagline}
            </p>
            <p className="mt-5 max-w-xl text-lg leading-relaxed text-brand-50/90">{t.heroSub}</p>
            <div className="mt-8 flex flex-col gap-3 sm:flex-row">
              <Link to="/signup" className={PRIMARY} data-testid="hero-start">
                {t.startFree}
                <svg
                  viewBox="0 0 24 24"
                  className="size-5"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <path d="M5 12h14M13 6l6 6-6 6" />
                </svg>
              </Link>
              <Link to="/login" className={SECONDARY} data-testid="hero-login">
                {t.login}
              </Link>
            </div>
            {sampleAvailable ? (
              <div className="mt-5 flex flex-col items-start gap-1.5">
                <button
                  type="button"
                  onClick={() => sample.mutate()}
                  disabled={sample.isPending}
                  aria-busy={sample.isPending || undefined}
                  className="press group inline-flex min-h-12 items-center gap-3 rounded-full bg-white py-1.5 pr-5 pl-1.5 text-left font-semibold text-brand-900 shadow-raised ring-4 ring-accent-300/70 hover:bg-brand-50 focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-accent-300 disabled:cursor-wait disabled:opacity-80"
                  data-testid="explore-sample"
                >
                  <span
                    className="flex size-9 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-brand-600 to-brand-800 text-white"
                    aria-hidden="true"
                  >
                    {sample.isPending ? (
                      <span className="size-4 animate-spin rounded-full border-2 border-white/40 border-t-white" />
                    ) : (
                      <svg viewBox="0 0 24 24" className="ml-0.5 size-4" fill="currentColor">
                        <path d="M8 5.5v13a1 1 0 0 0 1.5.86l11-6.5a1 1 0 0 0 0-1.72l-11-6.5A1 1 0 0 0 8 5.5z" />
                      </svg>
                    )}
                  </span>
                  {t.exploreSample}
                </button>
                <span className="block pl-2 text-sm text-brand-100">{t.sampleNote}</span>
              </div>
            ) : null}
            <InstallAppButton variant="button" tone="dark" className="mt-4" />
            {sample.error ? (
              <div className="mt-3 max-w-xl">
                <Alert tone="error">{sample.error.message}</Alert>
              </div>
            ) : null}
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
          </div>
          <PhoneMockup t={t} />
        </div>
        <svg className="absolute inset-x-0 bottom-0 -z-0 h-10 w-full text-white sm:h-14" viewBox="0 0 1440 80" preserveAspectRatio="none" aria-hidden="true">
          <path fill="currentColor" d="M0 80V40c240 30 480 40 720 20S1200 0 1440 30v50z" />
        </svg>
      </section>

      <Section id="how" title={t.howTitle} sub={t.howSub}>
        <ol className="relative grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <span
            className="absolute top-12 right-[12%] left-[12%] hidden h-0.5 bg-gradient-to-r from-brand-200 via-accent-200 to-brand-200 lg:block"
            aria-hidden="true"
          />
          {t.steps.map((s, i) => (
            <li key={s.title} className="relative">
              <Reveal delay={i * 90} className="h-full">
                <div className="lift h-full rounded-card border border-line bg-white p-6 shadow-card">
                  <span
                    className="relative flex size-12 items-center justify-center rounded-2xl bg-gradient-to-br from-brand-600 to-brand-800 text-xl font-extrabold text-white shadow-brand"
                    aria-hidden="true"
                  >
                    {i + 1}
                    <span className="absolute -top-1 -right-1 size-3 rounded-full bg-accent-400 ring-2 ring-white" />
                  </span>
                  <h3 className="mt-5 text-xl font-bold text-stone-900">{s.title}</h3>
                  <p className="mt-2 text-stone-600">{s.body}</p>
                </div>
              </Reveal>
            </li>
          ))}
        </ol>
      </Section>

      <Section id="features" title={t.featuresTitle} sub={t.featuresSub} tone="tint">
        <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 lg:[&>li:last-child]:col-span-3">
          {t.features.map((f, i) => (
            <li key={f.title}>
              <Reveal delay={(i % 3) * 80} className="h-full">
                <div className="lift group h-full rounded-card border border-line bg-white p-6 shadow-card">
                  <span
                    className={`flex size-12 items-center justify-center rounded-xl ring-1 transition-transform duration-300 group-hover:scale-105 ${
                      i % 3 === 1 ? "bg-accent-50 text-accent-700 ring-accent-200" : "bg-brand-50 text-brand-700 ring-brand-100"
                    }`}
                  >
                    <Icon d={FEATURE_ICONS[i] ?? FEATURE_ICONS[0]!} />
                  </span>
                  <h3 className="mt-4 text-lg font-bold text-stone-900">{f.title}</h3>
                  <p className="mt-1 text-stone-600">{f.body}</p>
                </div>
              </Reveal>
            </li>
          ))}
        </ul>
      </Section>

      <Section id="built-for" title={t.builtTitle}>
        <ul className="grid gap-4 md:grid-cols-3">
          {t.built.map((b, i) => (
            <li key={b.title}>
              <Reveal delay={i * 90} className="h-full">
                <div className="lift relative isolate h-full overflow-hidden rounded-card bg-brand-hero p-7 text-white shadow-raised">
                  <div className="absolute inset-0 -z-10 bg-mandi-pattern" aria-hidden="true" />
                  <span className="text-5xl leading-none font-extrabold text-white/15" aria-hidden="true">
                    0{i + 1}
                  </span>
                  <h3 className="mt-3 text-xl font-bold">{b.title}</h3>
                  <p className="mt-2 text-brand-100">{b.body}</p>
                </div>
              </Reveal>
            </li>
          ))}
        </ul>
      </Section>

      <Section id="languages" title={t.langTitle} sub={t.langSub} tone="tint">
        <Reveal>
          <ul className="flex flex-wrap gap-3" data-testid="language-strip">
            {NATIVE_LANGUAGES.map((l, i) => (
              <li
                key={l.code}
                lang={l.code}
                className={`lift flex items-baseline gap-2 rounded-card border bg-white px-5 py-3.5 text-2xl font-bold shadow-card ${
                  i === 0 ? "border-brand-300 text-brand-900 ring-2 ring-brand-100" : "border-line text-stone-900"
                }`}
              >
                {l.native}
                {l.code !== "en" ? (
                  <span lang="en" className="text-sm font-medium text-stone-600">
                    {l.english}
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        </Reveal>
      </Section>

      <Section id="trust" title={t.trustTitle}>
        <ul className="grid gap-4 md:grid-cols-3">
          {t.trust.map((x, i) => (
            <li key={x.title}>
              <Reveal delay={i * 90} className="h-full">
                <div className="h-full rounded-card border border-brand-100 bg-gradient-to-br from-brand-50 to-white p-6">
                  <span className="flex size-10 items-center justify-center rounded-xl bg-white text-brand-700 shadow-card" aria-hidden="true">
                    <Icon d="M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6zM9 12l2 2 4-4" className="size-5" />
                  </span>
                  <h3 className="mt-4 text-lg font-bold text-stone-900">{x.title}</h3>
                  <p className="mt-2 text-stone-700">{x.body}</p>
                </div>
              </Reveal>
            </li>
          ))}
        </ul>
      </Section>

      <Section id="faq" title={t.faqTitle} tone="tint">
        <div className="mx-auto flex max-w-3xl flex-col gap-3">
          {t.faq.map((f) => (
            <details
              key={f.q}
              className="group rounded-card border border-line bg-white px-5 shadow-card transition-shadow open:border-brand-200 open:shadow-raised"
            >
              <summary className="flex min-h-14 cursor-pointer list-none items-center justify-between gap-4 py-3 text-lg font-semibold text-stone-900 [&::-webkit-details-marker]:hidden">
                {f.q}
                <span
                  className="flex size-8 shrink-0 items-center justify-center rounded-full bg-brand-50 text-brand-800 transition-transform duration-300 group-open:rotate-180 group-open:bg-brand-700 group-open:text-white"
                  aria-hidden="true"
                >
                  <svg viewBox="0 0 24 24" className="size-4" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M6 9l6 6 6-6" />
                  </svg>
                </span>
              </summary>
              <p className="border-t border-line pt-3 pb-5 leading-relaxed text-stone-700">{f.a}</p>
            </details>
          ))}
        </div>
      </Section>

      <section aria-labelledby="cta-title" className="bg-surface-muted px-4 pb-16 sm:pb-24">
        <Reveal className="mx-auto max-w-5xl">
          <div className="relative isolate overflow-hidden rounded-sheet bg-brand-hero px-6 py-14 text-center shadow-float sm:px-12 sm:py-16">
            <div className="absolute inset-0 -z-10 bg-mandi-pattern" aria-hidden="true" />
            <div className="absolute -top-24 -right-16 -z-10 size-72 rounded-full bg-accent-400/25 blur-3xl" aria-hidden="true" />
            <div className="mx-auto flex max-w-3xl flex-col items-center">
              <span className="flex size-14 items-center justify-center rounded-2xl bg-white/10 text-accent-300 ring-1 ring-white/20" aria-hidden="true">
                <Icon d={FEATURE_ICONS[0]!} className="size-7" />
              </span>
              <h2 id="cta-title" className="mt-5 text-3xl font-extrabold tracking-tight text-white sm:text-4xl">
                {t.ctaTitle}
              </h2>
              <p className="mt-3 max-w-2xl text-lg text-brand-100">{t.ctaSub}</p>
              <div className="mt-8 flex w-full flex-col justify-center gap-3 sm:w-auto sm:flex-row">
                <Link to="/signup" className={PRIMARY}>
                  {t.startFree}
                </Link>
                <Link to="/login" className={SECONDARY}>
                  {t.login}
                </Link>
              </div>
            </div>
          </div>
        </Reveal>
      </section>
    </SiteShell>
  );
}
