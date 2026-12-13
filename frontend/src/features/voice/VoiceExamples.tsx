import { Card } from "../../components/ui";
import { VOICE_EXAMPLES, type HintKey } from "./hints";

/** What you can say — one example per action. The highlighted one comes from the screen you came from. */
export function VoiceExamples({ highlight }: { highlight: HintKey | null }) {
  return (
    <Card labelledBy="examples-title">
      <h2 id="examples-title" className="text-lg font-bold">
        What you can say
      </h2>
      <p className="text-sm text-stone-700">Speak naturally in Hindi or Hinglish. These are examples, not commands to memorise.</p>
      <p className="mt-2 rounded-control bg-brand-50 px-3 py-2 text-sm text-brand-900" data-testid="auto-record-note">
        Complete entries are recorded automatically and shown in a table. To fix one, say “galat hai, hata do” or tap Undo on its row.
      </p>
      <ul
        className="focus-ring scrollbar-none -mx-4 mt-3 flex snap-x snap-mandatory gap-2 overflow-x-auto px-4 pb-1 sm:mx-0 sm:grid sm:snap-none sm:grid-cols-2 sm:overflow-visible sm:px-0 sm:pb-0"
        data-testid="voice-examples"
        aria-label="Example phrases"
        tabIndex={0}
      >
        {VOICE_EXAMPLES.map((e) => {
          const on = e.key === highlight;
          return (
            <li
              key={e.key}
              className={`group relative flex w-64 shrink-0 snap-start gap-3 rounded-card sm:w-auto ${on ? "order-first sm:order-none" : ""} border px-3 py-2.5 transition-colors ${
                on ? "border-brand-700 bg-brand-50 shadow-raised ring-2 ring-brand-700/20" : "border-line bg-surface-muted hover:border-line-strong hover:bg-white"
              }`}
              data-testid="voice-example"
              data-key={e.key}
              aria-current={on ? "true" : undefined}
            >
              <span
                className={`mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-full ${on ? "bg-brand-900 text-white" : "bg-white text-brand-700 ring-1 ring-line"}`}
                aria-hidden="true"
              >
                <svg viewBox="0 0 24 24" className="size-4" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
                  <path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3" />
                </svg>
              </span>
              <span className="min-w-0">
                <span className="block text-xs font-bold tracking-wide text-brand-800 uppercase">{e.label}</span>
                <span className="block font-semibold break-words text-stone-900">“{e.say}”</span>
              </span>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}
