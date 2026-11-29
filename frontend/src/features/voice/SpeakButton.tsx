import { Link } from "react-router";
import { useWorkspace } from "../../state/workspace";
import { VOICE_EXAMPLES, type HintKey } from "./hints";

/** D40: the one way to start a record from a read-only screen. */
export function SpeakButton({ hint, label = "Speak", className = "" }: { hint?: HintKey; label?: string; className?: string }) {
  const ws = useWorkspace();
  const example = hint ? VOICE_EXAMPLES.find((e) => e.key === hint) : undefined;
  return (
    <div className={`flex flex-col gap-1 ${className}`}>
      <Link
        to={ws.path(hint ? `assistant?hint=${hint}` : "assistant")}
        className="inline-flex min-h-12 items-center justify-center gap-2 rounded-xl bg-brand-800 px-5 text-lg font-semibold text-white shadow-sm hover:bg-brand-900"
        data-testid="speak-button"
      >
        <svg viewBox="0 0 24 24" className="size-6" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
          <path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3" />
        </svg>
        {label}
      </Link>
      {example ? (
        <p className="text-sm text-stone-600">
          Try saying: <span className="font-semibold text-stone-800">“{example.say}”</span>
        </p>
      ) : null}
    </div>
  );
}
