import { Link } from "react-router";
import { formatDate } from "../../lib/format";
import { useWorkspace } from "../../state/workspace";
import { useCurrentDay } from "./hooks";

export function DayClosedBanner() {
  const ws = useWorkspace();
  const day = useCurrentDay(ws.workspaceId);
  const status = day.data?.status;
  if (status !== "closed" && status !== "closed_with_amendments") return null;
  return (
    <div role="status" className="border-b-2 border-sky-700 bg-sky-50 px-4 py-2 text-sky-950" data-testid="day-closed-banner">
      <p className="mx-auto max-w-3xl text-sm sm:text-base">
        <strong>{formatDate(day.data?.business_date)} is closed.</strong> New input will not be added to the closed day; it needs an explicit
        date choice.{" "}
        {ws.can("close_day") ? (
          <Link to={ws.path("day-close")} className="font-semibold underline underline-offset-2">
            See close details
          </Link>
        ) : null}
      </p>
    </div>
  );
}
