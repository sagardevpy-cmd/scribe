import type { SiteCopy } from "./copy";

/** Illustration only (aria-hidden content is summarised by the figure caption). */
export function PhoneMockup({ t }: { t: SiteCopy }) {
  return (
    <figure className="relative mx-auto w-full max-w-[19rem]" aria-label={`${t.mock.voice} → ${t.mock.line}`}>
      <div className="absolute -inset-6 -z-10 rounded-[3rem] bg-gradient-to-br from-brand-100 via-white to-accent-100 blur-2xl" aria-hidden="true" />
      <div className="rounded-[2.5rem] border-[10px] border-stone-900 bg-stone-900 shadow-2xl" aria-hidden="true">
        <div className="overflow-hidden rounded-[1.8rem] bg-stone-50">
          <div className="flex items-center justify-between bg-brand-800 px-4 py-3 text-white">
            <span className="text-sm font-bold">TradeScribe</span>
            <span className="rounded-full bg-white/15 px-2 py-0.5 text-xs">Vijay Agency</span>
          </div>
          <div className="flex flex-col gap-3 p-3">
            <div className="ml-6 rounded-2xl rounded-tr-sm bg-brand-100 p-3">
              <div className="flex items-center gap-2">
                <span className="flex size-8 items-center justify-center rounded-full bg-brand-800 text-white">
                  <svg viewBox="0 0 24 24" className="size-4" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round">
                    <path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3" />
                  </svg>
                </span>
                <span className="flex h-6 flex-1 items-center gap-[3px]">
                  {[6, 14, 9, 18, 11, 20, 8, 15, 10, 17, 7, 13, 9, 16, 6].map((h, i) => (
                    <span key={i} className="w-[3px] rounded-full bg-brand-700" style={{ height: `${h}px` }} />
                  ))}
                </span>
                <span className="text-xs font-semibold text-brand-900">{t.mock.heard}</span>
              </div>
              <p className="mt-2 text-xs leading-snug text-stone-700">“{t.mock.voice}”</p>
            </div>
            <div className="mr-2 rounded-2xl rounded-tl-sm border-2 border-accent-400 bg-white p-3 shadow-sm">
              <p className="inline-flex rounded-full bg-accent-100 px-2 py-0.5 text-[11px] font-bold text-accent-700">{t.mock.draft}</p>
              <p className="mt-2 text-lg font-bold tabular text-stone-900">{t.mock.line}</p>
              <p className="text-xs text-stone-600">{t.mock.who}</p>
              <p className="mt-1 text-xs font-semibold text-brand-800">{t.mock.after}</p>
              <div className="mt-3 grid grid-cols-[1fr_auto] gap-2">
                <span className="rounded-lg bg-brand-800 py-2 text-center text-sm font-bold text-white">{t.mock.confirm}</span>
                <span className="rounded-lg border-2 border-brand-800 px-3 py-2 text-center text-sm font-bold text-brand-900">{t.mock.change}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
      <figcaption className="mt-3 text-center text-sm text-stone-600">{t.mock.caption}</figcaption>
    </figure>
  );
}
