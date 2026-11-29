import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { documentKeys, documentsApi } from "../../api/documents";
import type { Lot } from "../../api/types";
import { countOf, greetingFor, isZeroDecimal, stockByUnit } from "../../components/app/dashboard";
import { Icon, type IconName } from "../../components/app/icons";
import { Amount, Badge, StatTile } from "../../components/ui";
import { useCurrentDay } from "../../features/dayclose/hooks";
import { unreadCount, useNotifications } from "../../features/inbox/hooks";
import { useRecordingQueue } from "../../features/offline/useQueue";
import { moneyOutPaise, useActivity, type QuantityByUnit } from "../../features/views/activity";
import { longDate, useDayParam } from "../../features/views/day";
import { DayPicker, LiveNote, SpeakEntry } from "../../features/views/parts";
import { TodayTimeline } from "../../features/views/TodayTimeline";
import { formatQuantity } from "../../lib/decimal";
import { useLots } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";

const DAY_STATUS: Record<string, { label: string; tone: "brand" | "warning" | "neutral" }> = {
  open: { label: "Day open", tone: "brand" },
  reviewing_close: { label: "Closing under review", tone: "warning" },
  closed: { label: "Day closed", tone: "neutral" },
  closed_with_amendments: { label: "Day closed (corrected)", tone: "neutral" },
};

type AttentionTone = "warning" | "danger" | "accent" | "info";

const ATTENTION_TONES: Record<AttentionTone, string> = {
  warning: "bg-amber-50 text-amber-700",
  danger: "bg-red-50 text-red-700",
  accent: "bg-accent-50 text-accent-700",
  info: "bg-sky-50 text-sky-700",
};

interface AttentionItem {
  key: string;
  to: string;
  icon: IconName;
  tone: AttentionTone;
  title: string;
  detail: string;
  count: number;
}

function lotNeedsSettlement(lot: Lot): boolean {
  if (lot.status === "ready_to_close") return true;
  return lot.status === "open" && isZeroDecimal(lot.available_quantity) && !isZeroDecimal(lot.received_quantity);
}

function Quantities({ list, empty }: { list: QuantityByUnit[]; empty: string }) {
  if (list.length === 0) return <span className="text-stone-500">{empty}</span>;
  return (
    <span className="flex flex-wrap gap-x-3 gap-y-0.5 tabular">
      {list.map((q) => (
        <span key={q.unit}>{formatQuantity(q.quantity, q.unit)}</span>
      ))}
    </span>
  );
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

export function Home() {
  const ws = useWorkspace();
  const [date, setDate, isToday] = useDayParam();
  const canSpeak = ws.can("record_sales") || ws.can("record_arrivals") || ws.can("record_payments");
  const day = useCurrentDay(ws.workspaceId);
  const activity = useActivity(ws.workspaceId, date);
  const lots = useLots(ws.workspaceId, "");
  const canReports = ws.can("view_reports");
  const summary = useQuery({
    queryKey: documentKeys.report(ws.workspaceId, "day-summary", date),
    queryFn: () => documentsApi.report(ws.workspaceId, "day-summary", { date }) as Promise<{ excluded?: { pending_drafts?: number } }>,
    enabled: canReports && isToday,
    staleTime: 10_000,
    refetchInterval: 15_000,
  });
  const notifications = useNotifications(ws.workspaceId);
  const recordings = useRecordingQueue(ws.me.user.id, ws.workspaceId);

  const totals = activity.data?.totals;
  const allLots = lots.data?.items ?? [];
  const openLots = allLots.filter((l) => l.status === "open" && !isZeroDecimal(l.available_quantity));
  const stock = stockByUnit(openLots);
  const toSettle = allLots.filter(lotNeedsSettlement);
  const pendingDrafts = countOf(summary.data?.excluded?.pending_drafts);
  const failedRecordings = recordings.items.filter((r) => r.state === "failed").length;
  const unread = unreadCount(notifications.data);

  const statusKey = isToday ? (day.data?.status ?? activity.data?.day_status) : activity.data?.day_status;
  const dayStatus = statusKey ? DAY_STATUS[statusKey] : undefined;
  const firstName = ws.me.user.is_sample ? null : ws.me.user.display_name?.split(" ")[0];
  const totalsLoading = activity.isPending;

  const attention: AttentionItem[] = [];
  if (isToday && pendingDrafts > 0) {
    attention.push({ key: "drafts", to: ws.path("assistant"), icon: "draft", tone: "warning", title: "Drafts waiting for Confirm", detail: "Open Speak to confirm or cancel them", count: pendingDrafts });
  }
  if (isToday && failedRecordings > 0) {
    attention.push({ key: "rec", to: ws.path("offline"), icon: "cloudOff", tone: "danger", title: "Recordings that failed to send", detail: "Retry them from this device", count: failedRecordings });
  }
  if (isToday && toSettle.length > 0) {
    const only = toSettle.length === 1 ? toSettle[0] : undefined;
    attention.push({
      key: "settle",
      to: only ? ws.path(`lots/${only.id}`) : ws.path("lots"),
      icon: "scale",
      tone: "accent",
      title: "Lots sold out, ready to settle",
      detail: toSettle
        .slice(0, 3)
        .map((l) => `${l.short_ref} ${l.crop}`)
        .join(", "),
      count: toSettle.length,
    });
  }
  if (isToday && unread > 0) {
    attention.push({ key: "alerts", to: ws.path("inbox"), icon: "bell", tone: "info", title: "Unread alerts", detail: "Corrections, reminders and reports", count: unread });
  }

  return (
    <div className="flex flex-col gap-5 sm:gap-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <p className="text-sm font-medium text-stone-600" data-testid="home-date">
            {longDate(date)}
          </p>
          <h1 className="mt-0.5 text-2xl font-bold tracking-tight text-stone-900 sm:text-[1.75rem] sm:leading-tight" tabIndex={-1}>
            {isToday ? (
              <>
                {greetingFor()}
                {firstName ? `, ${firstName}` : ""}
              </>
            ) : (
              "Day story"
            )}
          </h1>
          <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-stone-600">
            <span lang="hi">{isToday ? "आज का हिसाब" : "उस दिन का हिसाब"}</span>
            {ws.workspace?.mandi_city ? <span>· {ws.workspace.mandi_city}</span> : null}
            {dayStatus ? (
              <Badge tone={dayStatus.tone} dot testId="home-day-status">
                {dayStatus.label}
              </Badge>
            ) : null}
          </p>
        </div>
        <div className="flex flex-col gap-2 sm:items-end">
          <DayPicker date={date} onChange={setDate} />
          <LiveNote fetching={activity.isFetching} updatedAt={activity.dataUpdatedAt} />
        </div>
      </div>

      {canSpeak && isToday ? (
        <Link
          to={ws.path("assistant")}
          className="relative flex min-h-24 items-center gap-4 overflow-hidden rounded-2xl bg-brand-800 px-5 py-4 text-white shadow-raised transition-colors hover:bg-brand-900"
          data-testid="home-speak"
        >
          <span className="pointer-events-none absolute -top-12 -right-10 size-44 rounded-full bg-brand-600/40" aria-hidden="true" />
          <span className="relative flex size-14 shrink-0 items-center justify-center rounded-full bg-white text-brand-800 shadow-raised" aria-hidden="true">
            <Icon name="mic" className="size-7" />
          </span>
          <span className="relative flex min-w-0 flex-col">
            <span className="text-xl font-bold sm:text-2xl">Speak</span>
            <span className="text-brand-100">Arrivals, sales and payments: just say it, then Confirm</span>
          </span>
        </Link>
      ) : null}

      <section aria-labelledby="totals-title">
        <h2 id="totals-title" className="sr-only">
          Totals for {longDate(date)}
        </h2>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4" data-testid="day-totals">
          <StatTile
            label="Farmers came"
            icon="truck"
            tone="neutral"
            loading={totalsLoading}
            value={<span className="tabular">{plural(totals?.arrivals_count ?? 0, "lot", "lots")}</span>}
            sub={<Quantities list={totals?.quantity_in ?? []} empty="Nothing arrived" />}
            testId="total-arrivals"
          />
          <StatTile
            label="Sales"
            icon="cart"
            loading={totalsLoading}
            value={<Amount paise={totals?.sales_gross_paise ?? "0"} size="lg" />}
            sub={`${plural(totals?.sales_count ?? 0, "sale", "sales")}${totals && totals.fee_only_count > 0 ? ` · ${totals.fee_only_count} fee-only (value not counted)` : ""}`}
            to={ws.path(isToday ? "sales" : `sales?date=${date}`)}
            testId="total-sales"
          />
          <StatTile
            label="Money in"
            icon="arrowDown"
            tone="success"
            loading={totalsLoading}
            value={<Amount paise={totals?.collections_paise ?? "0"} size="lg" />}
            sub="Collected from buyers"
            to={ws.path(isToday ? "money" : `money?date=${date}`)}
            testId="total-money-in"
          />
          <StatTile
            label="Money out"
            icon="arrowUp"
            tone="warning"
            loading={totalsLoading}
            value={<Amount paise={totals ? moneyOutPaise(totals) : "0"} size="lg" />}
            sub="Payouts, advances and costs"
            to={ws.path(isToday ? "money" : `money?date=${date}`)}
            testId="total-money-out"
          />
        </div>
        {isToday ? (
          <div className="mt-3">
            <StatTile
              label="Stock on hand now"
              icon="box"
              tone="neutral"
              to={ws.path("lots")}
              loading={lots.isPending}
              value={<Quantities list={stock} empty="No stock" />}
              sub={openLots.length === 1 ? "In 1 open lot" : `In ${openLots.length} open lots`}
              testId="stat-stock"
            />
          </div>
        ) : null}
      </section>

      {attention.length > 0 ? (
        <section aria-labelledby="attention-title" className="rounded-xl border border-line bg-white p-3 shadow-card sm:p-4">
          <h2 id="attention-title" className="mb-1 text-lg font-semibold text-stone-900">
            Needs attention
          </h2>
          <ul className="-mx-1 flex flex-col">
            {attention.map((a) => (
              <li key={a.key}>
                <Link to={a.to} className="flex min-h-14 items-center gap-3 rounded-lg px-2 py-2 transition-colors hover:bg-stone-50" data-testid="attention-item">
                  <span className={`flex size-10 shrink-0 items-center justify-center rounded-lg ${ATTENTION_TONES[a.tone]}`}>
                    <Icon name={a.icon} className="size-5" />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block font-semibold text-stone-900">{a.title}</span>
                    <span className="block truncate text-sm text-stone-600">{a.detail}</span>
                  </span>
                  <span className="tabular rounded-full bg-stone-100 px-2.5 py-0.5 text-sm font-bold text-stone-800">{a.count}</span>
                  <Icon name="chevronRight" className="size-4 text-stone-500" />
                </Link>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <section aria-labelledby="story-title">
        <div className="mb-2 flex items-center justify-between gap-3">
          <h2 id="story-title" className="text-lg font-semibold text-stone-900">
            {isToday ? "Today, from the beginning" : "The day, from the beginning"}
          </h2>
          {ws.can("close_day") && isToday && day.data?.status === "open" ? (
            <SpeakEntry hint="dayclose" label="Close the day" size="sm" />
          ) : null}
        </div>
        <TodayTimeline data={activity.data} loading={activity.isPending} error={activity.error} isToday={isToday} canSpeak={canSpeak} />
      </section>
    </div>
  );
}
