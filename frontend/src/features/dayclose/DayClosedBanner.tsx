import { Link } from "react-router";
import { Icon } from "../../components/app/icons";
import { formatDate } from "../../lib/format";
import { useWorkspace } from "../../state/workspace";
import { useCurrentDay } from "./hooks";

export function DayClosedBanner() {
  const ws = useWorkspace();
  const day = useCurrentDay(ws.workspaceId);
  const status = day.data?.status;
  if (status !== "closed" && status !== "closed_with_amendments") return null;
  return (
    <div role="status" className="animate-fade-in border-b-2 border-sky-700 bg-gradient-to-r from-sky-50 via-white to-sky-50 px-4 py-2.5 text-sky-950" data-testid="day-closed-banner">
      <p className="mx-auto flex max-w-3xl items-start gap-2.5 text-sm sm:text-base">
        <span className="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full bg-sky-100 text-sky-800" aria-hidden="true">
          <Icon name="lock" className="size-3.5" />
        </span>
        <span>
        <strong>{formatDate(day.data?.business_date)} is closed.</strong> New input will not be added to the closed day; it needs an explicit
        date choice.{" "}
        {ws.can("close_day") ? (
          <Link to={ws.path("day-close")} className="font-semibold underline underline-offset-2">
            See close details
          </Link>
        ) : null}
        </span>
      </p>
    </div>
  );
}
