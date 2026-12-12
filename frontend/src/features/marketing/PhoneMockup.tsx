import type { SiteCopy } from "./copy";

const BARS = [6, 14, 9, 18, 11, 20, 8, 15, 10, 17, 7, 13, 9, 16, 6, 12];

/* Local keyframes for the illustration only; everything is still under prefers-reduced-motion. */
const MOCK_CSS = `
@keyframes ts-wave { 0%,100% { transform: scaleY(.35) } 50% { transform: scaleY(1) } }
@keyframes ts-float { 0%,100% { transform: translateY(0) } 50% { transform: translateY(-6px) } }
@media (prefers-reduced-motion: no-preference) {
  .ts-wave-bar { animation: ts-wave 1.1s ease-in-out infinite; transform-origin: center; }
  .ts-float { animation: ts-float 6s ease-in-out infinite; }
}
`;

/** Illustration only (aria-hidden content is summarised by the figure caption). */
export function PhoneMockup({ t }: { t: SiteCopy }) {
  return (
    <figure className="relative mx-auto w-full max-w-[19rem]" aria-label={`${t.mock.voice} → ${t.mock.line}`}>
      <style>{MOCK_CSS}</style>
      <div className="absolute -inset-10 -z-10 rounded-full bg-[radial-gradient(closest-side,rgb(251_159_36/0.35),transparent)] blur-2xl" aria-hidden="true" />
      <div className="ts-float relative" aria-hidden="true">
        <div className="rounded-[2.6rem] bg-gradient-to-b from-stone-700 to-stone-950 p-[10px] shadow-[0_30px_60px_-15px_rgb(0_0_0/0.55),inset_0_0_0_1px_rgb(255_255_255/0.12)]">
          <div className="relative overflow-hidden rounded-[2rem] bg-surface-muted">
            <div className="absolute top-2 left-1/2 z-10 h-5 w-20 -translate-x-1/2 rounded-full bg-stone-950" />
            <div className="bg-brand-hero px-4 pt-9 pb-4 text-white">
              <div className="flex items-center justify-between">
                <span className="text-sm font-bold">TradeScribe</span>
                <span className="rounded-full bg-white/15 px-2 py-0.5 text-xs ring-1 ring-white/20">Vijay Agency</span>
              </div>
              <div className="mt-4 flex items-center gap-3">
                <span className="relative flex size-11 shrink-0 items-center justify-center rounded-full bg-accent-400 text-brand-950 shadow-lg">
                  <span className="absolute inset-0 rounded-full bg-accent-300/60 animate-mic-pulse" />
                  <svg viewBox="0 0 24 24" className="relative size-5" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round">
                    <path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3" />
                  </svg>
                </span>
                <span className="flex h-8 flex-1 items-center gap-[3px]">
                  {BARS.map((h, i) => (
                    <span
                      key={i}
                      className="ts-wave-bar w-[3px] rounded-full bg-white/85"
                      style={{
                        height: `${h + 6}px`,
                        animationDelay: `${(i % 6) * 0.12}s`,
                      }}
                    />
                  ))}
                </span>
              </div>
            </div>
            <div className="flex flex-col gap-3 p-3">
              <div className="ml-5 rounded-2xl rounded-tr-sm bg-brand-50 p-3 ring-1 ring-brand-100 animate-fade-up stagger-3">
                <span className="text-[11px] font-bold tracking-wide text-brand-800 uppercase">{t.mock.heard}</span>
                <p className="mt-1 text-xs leading-snug text-stone-700">“{t.mock.voice}”</p>
              </div>
              <div
                className="mr-1 rounded-2xl rounded-tl-sm border border-accent-300 bg-white p-3 shadow-raised animate-pop"
                style={{ animationDelay: "0.9s" }}
              >
                <p className="inline-flex items-center gap-1 rounded-full bg-accent-100 px-2 py-0.5 text-[11px] font-bold text-accent-700">
                  <span className="size-1.5 rounded-full bg-accent-500" />
                  {t.mock.draft}
                </p>
                <p className="mt-2 text-lg font-bold tabular text-stone-900">{t.mock.line}</p>
                <p className="text-xs text-stone-600">{t.mock.who}</p>
                <p className="mt-1 text-xs font-semibold text-brand-800">{t.mock.after}</p>
                <div className="mt-3 grid grid-cols-[1fr_auto] gap-2">
                  <span className="rounded-lg bg-gradient-to-b from-brand-600 to-brand-800 py-2 text-center text-sm font-bold text-white shadow-brand">
                    {t.mock.confirm}
                  </span>
                  <span className="rounded-lg border border-line-strong px-3 py-2 text-center text-sm font-bold text-brand-900">{t.mock.change}</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
      <figcaption className="mt-4 text-center text-sm text-brand-100">{t.mock.caption}</figcaption>
    </figure>
  );
}
