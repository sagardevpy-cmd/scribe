import { useCallback } from "react";
import { useSearchParams } from "react-router";
import { todayInKolkata } from "../../lib/format";

const ISO = /^(\d{4})-(\d{2})-(\d{2})$/;

export function isIsoDate(v: string | null | undefined): v is string {
  if (!v) return false;
  const m = ISO.exec(v);
  if (!m) return false;
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])));
  return d.getUTCFullYear() === Number(m[1]) && d.getUTCMonth() === Number(m[2]) - 1 && d.getUTCDate() === Number(m[3]);
}

export function shiftDate(date: string, days: number): string {
  const m = ISO.exec(date);
  if (!m) return date;
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]) + days));
  return d.toISOString().slice(0, 10);
}

export function clampToToday(date: string, today: string = todayInKolkata()): string {
  return date > today ? today : date;
}

export function longDate(date: string): string {
  const m = ISO.exec(date);
  if (!m) return date;
  const d = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]), 12));
  return new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", weekday: "long", day: "numeric", month: "long", year: "numeric" }).format(d);
}

/** The business date shown by a read-only section, kept in `?date=` so it survives reloads and links. */
export function useDayParam(): [string, (next: string) => void, boolean] {
  const [params, setParams] = useSearchParams();
  const today = todayInKolkata();
  const raw = params.get("date");
  const date = isIsoDate(raw) ? clampToToday(raw, today) : today;
  const setDate = useCallback(
    (next: string) => {
      setParams(
        (prev) => {
          const out = new URLSearchParams(prev);
          if (!isIsoDate(next) || next >= todayInKolkata()) out.delete("date");
          else out.set("date", next);
          return out;
        },
        { replace: true },
      );
    },
    [setParams],
  );
  return [date, setDate, date === today];
}
