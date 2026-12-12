import type { ReactNode } from "react";
import { Link } from "react-router";
import { Icon, type IconName } from "../../components/app/icons";
import { formatDateTime, formatTime, todayInKolkata } from "../../lib/format";
import { useWorkspace } from "../../state/workspace";
import type { HintKey } from "../voice/hints";
import type { ActivityItem } from "./activity";
import { shiftDate } from "./day";
import { describeItem, itemAmount, itemLink, kindIcon } from "./describe";

const ICON_TONES: Record<string, string> = {
  arrival: "bg-sky-50 text-sky-700",
  sale: "bg-brand-50 text-brand-700",
  money: "bg-amber-50 text-amber-700",
  lot: "bg-stone-100 text-stone-700",
  correction: "bg-accent-50 text-accent-700",
  day: "bg-stone-100 text-stone-700",
};

export function ActivityLine({ item, showTime = true, withDate = false }: { item: ActivityItem; showTime?: boolean; withDate?: boolean }) {
  const ws = useWorkspace();
  const { title, detail } = describeItem(item);
  const amount = itemAmount(item);
  const to = itemLink(ws, item);
  const body = (
    <>
      <span className={`flex size-10 shrink-0 items-center justify-center rounded-xl ring-1 ring-black/5 ${ICON_TONES[item.group] ?? ICON_TONES.lot}`}>
        <Icon name={kindIcon(item.kind)} className="size-5" />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block font-semibold break-words text-stone-900">
          {title}
          {item.reversed ? <span className="ml-2 text-sm font-semibold text-accent-800">(corrected)</span> : null}
        </span>
        <span className="block text-sm break-words text-stone-600">
          {detail}
          {showTime && item.at ? <span className="tabular">{detail ? " · " : ""}{withDate ? formatDateTime(item.at) : formatTime(item.at)}</span> : null}
        </span>
      </span>
      {amount ? (
        <span className="shrink-0 text-right">
          <span className="tabular block font-bold whitespace-nowrap text-stone-900">{amount.text}</span>
          {amount.label ? (
            <span className={`block text-xs font-semibold whitespace-nowrap ${amount.tone === "in" ? "text-emerald-800" : amount.tone === "out" ? "text-amber-800" : "text-stone-600"}`}>
              {amount.label}
            </span>
          ) : null}
        </span>
      ) : null}
      {to ? <Icon name="chevronRight" className="size-4 self-center text-stone-500" /> : null}
    </>
  );
  const cls = "flex min-h-16 items-start gap-3 rounded-control px-2 py-2.5";
  return (
    <li data-testid="activity-line" data-kind={item.kind}>
      {to ? (
        <Link to={to} className={`${cls} focus-ring transition-colors hover:bg-surface-muted active:bg-surface-sunken`}>
          {body}
        </Link>
      ) : (
        <div className={cls}>{body}</div>
      )}
    </li>
  );
}

/** Read-only empty state: tells the user what to say, never offers a form. */
export function VoiceEmpty({ icon, title, say, hint, children, showSpeak = true }: { icon: IconName; title: string; say: string; hint: HintKey; children?: ReactNode; showSpeak?: boolean }) {
  return (
    <div className="flex flex-col items-center rounded-card border border-dashed border-line-strong bg-gradient-to-b from-surface-muted to-white px-5 py-7 text-center" data-testid="voice-empty">
      <span className="relative flex size-14 items-center justify-center rounded-2xl bg-gradient-to-br from-brand-50 to-brand-100 text-brand-700 shadow-card ring-1 ring-brand-200/60">
        <Icon name={icon} className="size-7" />
        <span className="absolute -top-1 -right-1 size-3 rounded-full bg-accent-500 ring-2 ring-white" aria-hidden="true" />
      </span>
      <p className="mt-3 font-semibold text-stone-900">{title}</p>
      <p className="mt-1 max-w-sm text-sm text-stone-600">
        Tap Speak and say: <span className="font-semibold text-stone-800">“{say}”</span>
      </p>
      {children ? <div className="mt-1 max-w-sm text-sm text-stone-600">{children}</div> : null}
      {showSpeak ? <SpeakEntry hint={hint} className="mt-4" /> : null}
    </div>
  );
}

/** Compact Speak link for section headers. */
export function SpeakEntry({ hint, label = "Speak", className = "", size = "md" }: { hint: HintKey; label?: string; className?: string; size?: "sm" | "md" }) {
  const ws = useWorkspace();
  const look =
    size === "sm"
      ? "gap-1.5 border border-brand-300 bg-brand-50 px-3 text-sm text-brand-800 hover:border-brand-600 hover:bg-brand-100"
      : "gap-2 bg-gradient-to-b from-brand-600 to-brand-800 px-5 text-white shadow-brand hover:from-brand-700 hover:to-brand-900";
  return (
    <Link
      to={ws.path(`assistant?hint=${hint}`)}
      className={`focus-ring press inline-flex min-h-11 items-center justify-center rounded-control font-semibold whitespace-nowrap ${look} ${className}`}
      data-testid={`speak-${hint}`}
    >
      <Icon name="mic" className={size === "sm" ? "size-4" : "size-5"} />
      {label}
    </Link>
  );
}

export function SectionTitle({ id, title, hindi, action, count }: { id: string; title: string; hindi?: string; action?: ReactNode; count?: number }) {
  return (
    <div className="mb-2 flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
      <h2 id={id} className="flex flex-wrap items-baseline gap-x-2 text-lg font-semibold text-stone-900">
        {title}
        {hindi ? (
          <span lang="hi" className="text-base font-medium text-stone-600">
            {hindi}
          </span>
        ) : null}
        {count !== undefined ? <span className="tabular rounded-full bg-brand-50 px-2 py-0.5 text-sm font-bold text-brand-800 ring-1 ring-brand-200">{count}</span> : null}
      </h2>
      {action}
    </div>
  );
}

export function DayPicker({ date, onChange, id = "view-date" }: { date: string; onChange: (d: string) => void; id?: string }) {
  const today = todayInKolkata();
  const isToday = date >= today;
  const btn =
    "focus-ring press inline-flex size-11 items-center justify-center rounded-control border border-line-strong bg-white text-stone-800 shadow-card hover:border-brand-600 hover:bg-brand-50 disabled:cursor-not-allowed disabled:opacity-50 disabled:shadow-none";
  return (
    <div className="flex items-center gap-2" data-testid="day-picker">
      <button type="button" className={btn} onClick={() => onChange(shiftDate(date, -1))} aria-label="Previous day">
        <Icon name="chevronRight" className="size-5 rotate-180" />
      </button>
      <label htmlFor={id} className="sr-only">
        Business date
      </label>
      <input
        id={id}
        type="date"
        value={date}
        max={today}
        onChange={(e) => {
          if (e.target.value) onChange(e.target.value);
        }}
        className="tabular min-h-11 min-w-0 rounded-control border border-line-strong bg-white px-3 text-base font-medium text-stone-900 shadow-card focus:border-brand-600 focus:ring-3 focus:ring-brand-100 focus:outline-none"
        data-testid="day-input"
      />
      <button type="button" className={btn} onClick={() => onChange(shiftDate(date, 1))} disabled={isToday} aria-label="Next day">
        <Icon name="chevronRight" className="size-5" />
      </button>
      {!isToday ? (
        <button type="button" onClick={() => onChange(today)} className="focus-ring min-h-11 rounded-control px-2 font-semibold text-brand-800 hover:bg-brand-50">
          Today
        </button>
      ) : null}
    </div>
  );
}

export function LiveNote({ fetching, updatedAt }: { fetching: boolean; updatedAt: number }) {
  return (
    <p className="flex items-center gap-1.5 text-xs text-stone-600" aria-live="off" data-testid="live-note">
      <span className="relative flex size-2" aria-hidden="true">
        {fetching ? <span className="animate-mic-pulse absolute inset-0 rounded-full bg-brand-500" /> : null}
        <span className={`relative size-2 rounded-full ${fetching ? "bg-brand-600" : "bg-emerald-600"}`} />
      </span>
      {updatedAt ? `Updated ${formatTime(new Date(updatedAt).toISOString())}` : "Live"}
      <span className="sr-only">. This page refreshes on its own.</span>
    </p>
  );
}

export function FilterPills<T extends string>({ label, options, value, onChange }: { label: string; options: { value: T; label: string; count?: number }[]; value: T; onChange: (v: T) => void }) {
  return (
    <div className="flex flex-wrap gap-2" role="group" aria-label={label}>
      {options.map((o) => {
        const active = value === o.value;
        return (
          <button
            key={o.value}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(o.value)}
            className={`focus-ring press min-h-11 rounded-full border px-3.5 text-sm font-semibold ${active ? "border-brand-700 bg-brand-700 text-white shadow-brand" : "border-line-strong bg-white text-stone-800 hover:border-brand-600"}`}
          >
            {o.label}
            {o.count !== undefined ? <span className="tabular ml-1.5">{o.count}</span> : null}
          </button>
        );
      })}
    </div>
  );
}
