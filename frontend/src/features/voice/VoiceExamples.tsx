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
      <ul className="mt-3 grid gap-2 sm:grid-cols-2" data-testid="voice-examples">
        {VOICE_EXAMPLES.map((e) => {
          const on = e.key === highlight;
          return (
            <li
              key={e.key}
              className={`rounded-xl border-2 px-3 py-2 ${on ? "border-brand-700 bg-brand-50" : "border-stone-200 bg-white"}`}
              data-testid="voice-example"
              data-key={e.key}
              aria-current={on ? "true" : undefined}
            >
              <p className="text-sm font-semibold text-stone-600">{e.label}</p>
              <p className="font-semibold text-stone-900">“{e.say}”</p>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}
