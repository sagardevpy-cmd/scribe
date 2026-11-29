import { LENA_DENA_LABELS, lenaDena } from "./balance";

const TONES = { lena: "text-emerald-800", dena: "text-amber-800", settled: "text-stone-600" } as const;

export function LenaDenaAmount({ toUsPaise, size = "md", testId }: { toUsPaise: string | null | undefined; size?: "sm" | "md" | "lg"; testId?: string }) {
  const { amount, direction } = lenaDena(toUsPaise);
  const label = LENA_DENA_LABELS[direction];
  const text = size === "lg" ? "text-2xl font-bold" : size === "md" ? "text-lg font-bold" : "text-base font-semibold";
  return (
    <span className="inline-flex flex-col items-end" data-testid={testId} data-direction={direction}>
      {direction === "settled" ? (
        <span className={`text-sm font-semibold ${TONES.settled}`}>
          <span lang="hi">{label.hi}</span> · {label.en}
        </span>
      ) : (
        <>
          <span className={`tabular whitespace-nowrap ${text} text-stone-900`}>{amount}</span>
          <span className={`text-xs font-semibold whitespace-nowrap ${TONES[direction]}`}>
            <span lang="hi">{label.hi}</span> · {label.en}
          </span>
        </>
      )}
    </span>
  );
}
