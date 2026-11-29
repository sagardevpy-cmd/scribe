import { Alert, Card, Loading, PageTitle } from "../../components/ui";
import { formatDate, formatDateTime, todayInKolkata } from "../../lib/format";
import { useWorkspace } from "../../state/workspace";
import { SpeakButton } from "../voice/SpeakButton";
import { errorText } from "./errors";
import { useCurrentDay } from "./hooks";

const STATUS_LABEL: Record<string, string> = {
  open: "Open — still recording",
  reviewing_close: "Close is being reviewed",
  closed: "Closed",
  closed_with_amendments: "Closed (with later corrections)",
};

/** D40: read-only. The owner closes the day by voice and confirms the day-close draft card in the assistant. */
export function DayClosePage() {
  const ws = useWorkspace();
  const day = useCurrentDay(ws.workspaceId);
  if (day.isPending) return <Loading label="Loading today's status…" />;
  const businessDate = day.data?.business_date ?? todayInKolkata();
  const status = day.data?.status ?? "open";
  const closed = status === "closed" || status === "closed_with_amendments";

  return (
    <>
      <PageTitle sub={`Business day ${formatDate(businessDate)} (India time)`}>Close the day</PageTitle>
      {day.isError ? <Alert tone="error">{errorText(day.error)}</Alert> : null}

      <Card labelledBy="day-status-title" className={closed ? "border-2 border-brand-700" : ""}>
        <h2 id="day-status-title" className="text-lg font-bold" data-testid={closed ? "day-closed" : "day-open"}>
          {closed ? "Day closed" : "Day open"}
        </h2>
        <p className="mt-1 text-stone-800" data-testid="day-status">
          {STATUS_LABEL[status] ?? status}
          {closed && day.data?.closed_at ? ` · ${formatDateTime(day.data.closed_at)}` : ""}
          {closed && day.data?.closed_by_name ? ` by ${day.data.closed_by_name}` : ""}
        </p>
        {status === "closed_with_amendments" ? (
          <p className="mt-2 text-sm text-stone-700">Corrections were made after closing. The original close snapshot is kept.</p>
        ) : null}
        {closed ? (
          <p className="mt-2 text-sm text-stone-700">Anything recorded now needs an explicit date choice — it is never silently added to the closed day.</p>
        ) : (
          <p className="mt-2 text-sm text-stone-700">The day stays open until the owner closes it. Reminders and midnight never close it.</p>
        )}
      </Card>

      {!closed ? (
        <Card className="mt-4" labelledBy="day-close-voice-title">
          <h2 id="day-close-voice-title" className="text-lg font-bold">
            {ws.can("close_day") ? "Close today by voice" : "Only the owner can close the day"}
          </h2>
          {ws.can("close_day") ? (
            <>
              <p className="mt-1 text-stone-700">
                Say “aaj ka din band karo”. The assistant shows pending drafts, failed recordings and open lots in a day-close card. Decide unsold stock
                by voice (carry forward, return or close the lot), then press Confirm on the card.
              </p>
              <SpeakButton hint="dayclose" className="mt-3" />
            </>
          ) : (
            <p className="mt-1 text-stone-700">Ask the owner to close the day. You can keep recording work until then.</p>
          )}
        </Card>
      ) : null}
    </>
  );
}
