import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { documentKeys, documentsApi } from "../../api/documents";
import type { Lot } from "../../api/types";
import { voiceApi } from "../../api/voice";
import { countOf, greetingFor, isZeroDecimal, longDateKolkata, stockByUnit } from "../../components/app/dashboard";
import { Icon, type IconName } from "../../components/app/icons";
import { Alert, Amount, BalanceAmount, Badge, Card, CardHeader, EmptyState, LinkButton, Skeleton, SkeletonList, StatTile, TextLink } from "../../components/ui";
import { useCurrentDay } from "../../features/dayclose/hooks";
import { targetPath, unreadCount, useNotifications } from "../../features/inbox/hooks";
import { useRecordingQueue } from "../../features/offline/useQueue";
import { formatQuantity } from "../../lib/decimal";
import { formatDateTime, todayInKolkata } from "../../lib/format";
import { absPaise, paiseSign } from "../../lib/money";
import { str } from "../../lib/payload";
import { useLots } from "../../state/queries";
import { useWorkspace, type WorkspaceContextValue } from "../../state/workspace";

interface SaleBlock {
  count?: string;
  gross_paise?: string;
}

interface DaySummary {
  sales?: { full_settlement?: SaleBlock; fee_only?: SaleBlock };
  commission_accrued_paise?: string;
  closing?: { buyer_dues_paise?: string; fee_receivable_paise?: string; farmer_payable_paise?: string; farmer_advances_paise?: string };
  excluded?: { pending_drafts?: number };
}

const DAY_STATUS: Record<string, { label: string; tone: "brand" | "warning" | "neutral" }> = {
  open: { label: "Day open", tone: "brand" },
  reviewing_close: { label: "Closing under review", tone: "warning" },
  closed: { label: "Day closed", tone: "neutral" },
  closed_with_amendments: { label: "Day closed (corrected)", tone: "neutral" },
};

const DOC_LABELS: Record<string, string> = {
  lot_patti: "Lot patti",
  farmer_daily_patti: "Farmer daily patti",
  buyer_statement: "Buyer statement",
};

function QuickAction({ to, icon, title, description }: { to: string; icon: IconName; title: string; description: string }) {
  return (
    <Link
      to={to}
      className="group flex min-h-20 flex-col items-start gap-2 rounded-xl border border-line bg-white p-3 shadow-card transition-colors hover:border-brand-300 hover:shadow-raised min-[420px]:flex-row min-[420px]:items-center min-[420px]:gap-3 min-[420px]:p-3.5"
    >
      <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-700 group-hover:bg-brand-100 min-[420px]:size-11">
        <Icon name={icon} className="size-6" />
      </span>
      <span className="min-w-0">
        <span className="block font-semibold text-stone-900">{title}</span>
        <span className="hidden text-sm text-stone-600 min-[420px]:block">{description}</span>
      </span>
    </Link>
  );
}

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

function AttentionRow({ item }: { item: AttentionItem }) {
  return (
    <li>
      <Link to={item.to} className="flex min-h-14 items-center gap-3 rounded-lg px-2 py-2 transition-colors hover:bg-stone-50" data-testid="attention-item">
        <span className={`flex size-10 shrink-0 items-center justify-center rounded-lg ${ATTENTION_TONES[item.tone]}`}>
          <Icon name={item.icon} className="size-5" />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block font-semibold text-stone-900">{item.title}</span>
          <span className="block truncate text-sm text-stone-600">{item.detail}</span>
        </span>
        <span className="tabular rounded-full bg-stone-100 px-2.5 py-0.5 text-sm font-bold text-stone-800">{item.count}</span>
        <Icon name="chevronRight" className="size-4 text-stone-500" />
      </Link>
    </li>
  );
}

interface ActivityItem {
  key: string;
  at: string;
  icon: IconName;
  title: string;
  detail: string;
  to: string;
}

function ActivityRow({ item }: { item: ActivityItem }) {
  return (
    <li>
      <Link to={item.to} className="flex min-h-14 items-center gap-3 rounded-lg px-2 py-2 transition-colors hover:bg-stone-50" data-testid="activity-item">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-stone-100 text-stone-700">
          <Icon name={item.icon} className="size-[18px]" />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate font-medium text-stone-900">{item.title}</span>
          <span className="block truncate text-sm text-stone-600">{item.detail}</span>
        </span>
        <span className="shrink-0 text-xs text-stone-600 tabular">{formatDateTime(item.at)}</span>
      </Link>
    </li>
  );
}

function isNegative(paise: string | null | undefined): boolean {
  return paiseSign(paise) < 0;
}

function positiveOrZero(paise: string | null | undefined): string {
  return paise && paiseSign(paise) > 0 ? paise : "0";
}

function magnitude(paise: string | null | undefined): string {
  return paise ? absPaise(paise) : "0";
}

function lotNeedsSettlement(lot: Lot): boolean {
  if (lot.status === "ready_to_close") return true;
  return lot.status === "open" && isZeroDecimal(lot.available_quantity) && !isZeroDecimal(lot.received_quantity);
}

function GettingStarted({ ws }: { ws: WorkspaceContextValue }) {
  const steps = [
    ws.can("manage_parties") ? { to: ws.path("parties/new"), title: "Add your farmers and buyers", detail: "Name, village or shop, and phone" } : null,
    ws.can("record_arrivals") ? { to: ws.path("lots/new"), title: "Record a lot arrival", detail: "Farmer, crop, unit and quantity" } : null,
    ws.can("record_sales") ? { to: ws.path("assistant"), title: "Speak your first sale", detail: "Say it in your language, check, then confirm" } : null,
  ].filter((s): s is { to: string; title: string; detail: string } => s !== null);
  if (steps.length === 0) return null;
  return (
    <Card labelledBy="start-title" className="border-brand-200 bg-gradient-to-br from-brand-50 to-white">
      <CardHeader id="start-title" title="Get your books started" sub="A few steps and today's numbers will show up here." />
      <ol className="grid gap-2 sm:grid-cols-3">
        {steps.map((s, i) => (
          <li key={s.to}>
            <Link to={s.to} className="flex h-full min-h-16 items-start gap-3 rounded-lg border border-line bg-white p-3 hover:border-brand-300">
              <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-brand-700 text-sm font-bold text-white">{i + 1}</span>
              <span>
                <span className="block font-semibold text-stone-900">{s.title}</span>
                <span className="block text-sm text-stone-600">{s.detail}</span>
              </span>
            </Link>
          </li>
        ))}
      </ol>
    </Card>
  );
}

function useAssistantDrafts(workspaceId: string, enabled: boolean) {
  const conv = useQuery({
    queryKey: ["workspace", workspaceId, "conversation", "current"],
    queryFn: () => voiceApi.currentConversation(workspaceId),
    enabled,
    retry: false,
  });
  const id = conv.data?.conversation_id ?? null;
  return useQuery({
    queryKey: ["workspace", workspaceId, "conversation", id, "recent"],
    queryFn: () => voiceApi.events(workspaceId, id ?? ""),
    enabled: enabled && Boolean(id),
    retry: false,
  });
}

export function Home() {
  const ws = useWorkspace();
  const today = todayInKolkata();
  const canReports = ws.can("view_reports");
  const day = useCurrentDay(ws.workspaceId);
  const lots = useLots(ws.workspaceId, "");
  const summary = useQuery({
    queryKey: documentKeys.report(ws.workspaceId, "day-summary", today),
    queryFn: () => documentsApi.report(ws.workspaceId, "day-summary", { date: today }) as Promise<DaySummary>,
    enabled: canReports,
    staleTime: 30_000,
  });
  const docs = useQuery({
    queryKey: documentKeys.list(ws.workspaceId),
    queryFn: () => documentsApi.documents(ws.workspaceId),
    staleTime: 30_000,
    retry: false,
  });
  const notifications = useNotifications(ws.workspaceId);
  const recordings = useRecordingQueue(ws.me.user.id, ws.workspaceId);
  const assistant = useAssistantDrafts(ws.workspaceId, ws.can("record_sales"));

  const allLots = lots.data?.items ?? [];
  const openLots = allLots.filter((l) => l.status === "open" && !isZeroDecimal(l.available_quantity));
  const stock = stockByUnit(openLots);
  const toSettle = allLots.filter(lotNeedsSettlement);
  const failedRecordings = recordings.items.filter((r) => r.state === "failed").length;
  const unread = unreadCount(notifications.data);
  const pendingDrafts = countOf(summary.data?.excluded?.pending_drafts);

  const fs = summary.data?.sales?.full_settlement;
  const fo = summary.data?.sales?.fee_only;
  const salesCount = countOf(fs?.count) + countOf(fo?.count);
  const feeOnlyCount = countOf(fo?.count);
  const closing = summary.data?.closing;
  const feeReceivable = closing?.fee_receivable_paise;

  const dayStatus = day.data?.status ? DAY_STATUS[day.data.status] : undefined;
  const firstName = ws.me.user.is_sample ? null : ws.me.user.display_name?.split(" ")[0];
  const isNew = lots.isSuccess && allLots.length === 0 && salesCount === 0;
  const summaryLoading = canReports && summary.isPending;

  const activity: ActivityItem[] = [
    ...allLots.map((l) => ({
      key: `lot-${l.id}`,
      at: l.created_at,
      icon: "truck" as const,
      title: `Lot ${l.short_ref} · ${l.crop}`,
      detail: `${l.farmer.display_name} · ${formatQuantity(l.received_quantity, l.unit)} received`,
      to: ws.path(`lots/${l.id}`),
    })),
    ...(docs.data?.items ?? []).map((d) => ({
      key: `doc-${d.id}`,
      at: d.created_at,
      icon: "file" as const,
      title: `${DOC_LABELS[d.type] ?? "Statement"} ${d.serial}`,
      detail: `${d.subject.label}${d.revision > 1 ? ` · version ${d.revision}` : ""}`,
      to: ws.path("statements"),
    })),
    ...(assistant.data?.items ?? []).flatMap((e) => {
      const b = e.body ?? {};
      const draftId = str(b["draft_id"]);
      if (e.kind !== "draft" || !draftId) return [];
      const saved = str(b["status"]) === "committed";
      return [
        {
          key: `ev-${e.id}`,
          at: e.created_at,
          icon: saved ? ("checkCircle" as const) : ("draft" as const),
          title: str(b["summary"]) ?? "Assistant draft",
          detail: saved ? "Saved from the assistant" : "Draft from the assistant",
          to: ws.path(`drafts/${draftId}`),
        },
      ];
    }),
    ...(notifications.data?.items ?? []).map((n) => {
      const target = targetPath(n.target);
      return { key: `n-${n.id}`, at: n.created_at, icon: "bell" as const, title: n.title, detail: n.body ?? "Alert", to: ws.path(target ?? "inbox") };
    }),
  ]
    .filter((a) => a.at)
    .sort((a, b) => (a.at < b.at ? 1 : a.at > b.at ? -1 : 0))
    .slice(0, 7);

  const attention: AttentionItem[] = [];
  if (pendingDrafts > 0) {
    attention.push({
      key: "drafts",
      to: ws.can("close_day") ? ws.path("day-close") : ws.path("assistant"),
      icon: "draft",
      tone: "warning",
      title: "Drafts not saved yet",
      detail: "Check and confirm them, or cancel",
      count: pendingDrafts,
    });
  }
  if (failedRecordings > 0) {
    attention.push({ key: "rec", to: ws.path("offline"), icon: "cloudOff", tone: "danger", title: "Recordings that failed to send", detail: "Retry them from this device", count: failedRecordings });
  }
  if (toSettle.length > 0) {
    const only = toSettle.length === 1 ? toSettle[0] : undefined;
    attention.push({
      key: "settle",
      to: only ? ws.path(`lots/${only.id}`) : ws.path("lots"),
      icon: "scale",
      tone: "accent",
      title: "Lots ready to settle",
      detail: toSettle
        .slice(0, 3)
        .map((l) => `${l.short_ref} ${l.crop}`)
        .join(", "),
      count: toSettle.length,
    });
  }
  if (unread > 0) {
    attention.push({ key: "alerts", to: ws.path("inbox"), icon: "bell", tone: "info", title: "Unread alerts", detail: "Corrections, reminders and reports", count: unread });
  }

  return (
    <div className="flex flex-col gap-5 sm:gap-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0">
          <p className="text-sm font-medium text-stone-600" data-testid="home-date">
            {longDateKolkata()}
          </p>
          <h1 className="mt-0.5 text-2xl font-bold tracking-tight text-stone-900 sm:text-[1.75rem] sm:leading-tight" tabIndex={-1}>
            {greetingFor()}
            {firstName ? `, ${firstName}` : ""}
          </h1>
          <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-stone-600">
            {ws.workspace?.mandi_city ? <span>{ws.workspace.mandi_city}</span> : null}
            {dayStatus ? (
              <Badge tone={dayStatus.tone} dot testId="home-day-status">
                {dayStatus.label}
              </Badge>
            ) : null}
          </p>
        </div>
        {ws.can("close_day") && day.data?.status === "open" ? (
          <LinkButton to={ws.path("day-close")} variant="secondary" size="sm" icon="calendar" className="self-start sm:self-auto">
            Close the day
          </LinkButton>
        ) : null}
      </div>

      <div className="grid gap-3 lg:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)]">
        {ws.can("record_sales") ? (
          <Link
            to={ws.path("assistant")}
            className="relative flex min-h-28 items-center gap-4 overflow-hidden rounded-2xl bg-brand-800 px-5 py-5 text-white shadow-raised transition-colors hover:bg-brand-900"
            data-testid="home-speak"
          >
            <span className="pointer-events-none absolute -top-12 -right-10 size-44 rounded-full bg-brand-600/40" aria-hidden="true" />
            <span className="pointer-events-none absolute -right-2 -bottom-20 size-36 rounded-full bg-accent-400/20" aria-hidden="true" />
            <span className="relative flex size-16 shrink-0 items-center justify-center rounded-full bg-white text-brand-800 shadow-raised" aria-hidden="true">
              <Icon name="mic" className="size-8" />
            </span>
            <span className="relative flex min-w-0 flex-col">
              <span className="text-2xl font-bold">Speak a sale</span>
              <span className="text-brand-100">Say it or type it, check the preview, then confirm</span>
            </span>
          </Link>
        ) : null}
        <div className="grid grid-cols-2 gap-3">
          {ws.can("record_arrivals") ? <QuickAction to={ws.path("lots/new")} icon="truck" title="New arrival" description="Farmer, crop, quantity" /> : null}
          {ws.can("record_sales") ? <QuickAction to={ws.path("sales/new")} icon="draft" title="Type a sale" description="Lot, buyer, rate" /> : null}
          {ws.can("record_payments") ? <QuickAction to={ws.path("money")} icon="wallet" title="Record payment" description="Received, paid, advance" /> : null}
          <QuickAction to={ws.path("statements")} icon="file" title="Statements" description="Patti and buyer bills" />
        </div>
      </div>

      {isNew ? <GettingStarted ws={ws} /> : null}

      <section aria-labelledby="today-title">
        <div className="mb-2 flex items-center justify-between gap-3">
          <h2 id="today-title" className="text-lg font-semibold text-stone-900">
            Today at a glance
          </h2>
          {canReports ? <TextLink to={ws.path("reports")}>Reports</TextLink> : null}
        </div>
        {summary.isError ? (
          <div className="mb-3">
            <Alert tone="warning">Today&apos;s figures couldn&apos;t load. Try again.</Alert>
          </div>
        ) : null}
        <div className="grid grid-cols-1 gap-3 min-[420px]:grid-cols-2 lg:grid-cols-3" data-testid="dashboard-stats">
          {canReports ? (
            <StatTile
              label="Sales today"
              icon="chart"
              loading={summaryLoading}
              value={<Amount paise={fs?.gross_paise ?? "0"} size="lg" />}
              sub={`${salesCount === 1 ? "1 sale" : `${salesCount} sales`}${feeOnlyCount > 0 ? ` · ${feeOnlyCount} fee-only (value not counted)` : ""}`}
              testId="stat-sales"
            />
          ) : null}
          {canReports ? (
            <StatTile
              label="Commission today"
              icon="rupee"
              tone="success"
              loading={summaryLoading}
              value={<BalanceAmount paise={summary.data?.commission_accrued_paise ?? "0"} negativeLabel="reduced by corrections" size="lg" />}
              sub="Earned on today's sales"
              testId="stat-commission"
            />
          ) : null}
          <StatTile
            label="Stock on hand"
            icon="box"
            tone="neutral"
            to={ws.path("lots")}
            loading={lots.isPending}
            value={
              stock.length === 0 ? (
                <span className="text-stone-500">No stock</span>
              ) : (
                <span className="flex flex-wrap gap-x-3 gap-y-0.5 tabular">
                  {stock.map((s) => (
                    <span key={s.unit}>{formatQuantity(s.quantity, s.unit)}</span>
                  ))}
                </span>
              )
            }
            sub={openLots.length === 1 ? "In 1 open lot" : `In ${openLots.length} open lots`}
            testId="stat-stock"
          />
          {canReports ? (
            <StatTile
              label="Dues to collect"
              icon="arrowDown"
              tone="accent"
              to={ws.path("reports")}
              loading={summaryLoading}
              value={<Amount paise={positiveOrZero(closing?.buyer_dues_paise)} size="lg" />}
              sub={
                isNegative(closing?.buyer_dues_paise) ? (
                  <>
                    You owe buyers <Amount paise={magnitude(closing?.buyer_dues_paise)} size="sm" />
                  </>
                ) : feeReceivable && paiseSign(feeReceivable) > 0 ? (
                  <>
                    Buyers owe you · fees due <Amount paise={feeReceivable} size="sm" />
                  </>
                ) : (
                  "Buyers owe you"
                )
              }
              testId="stat-dues"
            />
          ) : null}
          {canReports ? (
            <StatTile
              label="Payable to farmers"
              icon="arrowUp"
              tone="warning"
              to={ws.path("reports")}
              loading={summaryLoading}
              value={<Amount paise={positiveOrZero(closing?.farmer_payable_paise)} size="lg" />}
              sub={
                <>
                  {isNegative(closing?.farmer_payable_paise) ? (
                    <span className="block font-semibold text-accent-800" data-testid="stat-farmers-owe">
                      Farmers owe you <Amount paise={magnitude(closing?.farmer_payable_paise)} size="sm" /> (charges)
                    </span>
                  ) : null}
                  <span className="block">
                    Advances outstanding <Amount paise={positiveOrZero(closing?.farmer_advances_paise)} size="sm" />
                  </span>
                </>
              }
              testId="stat-payables"
            />
          ) : null}
          {ws.can("record_payments") ? (
            <Link
              to={ws.path("money")}
              className="flex min-h-28 flex-col justify-between gap-3 rounded-xl border border-dashed border-brand-300 bg-brand-50/60 p-4 transition-colors hover:bg-brand-50"
            >
              <span className="text-sm font-medium text-brand-800">Collect dues, pay farmers or give an advance</span>
              <span className="inline-flex items-center gap-1 font-semibold text-brand-800">
                Open money
                <Icon name="chevronRight" className="size-4" />
              </span>
            </Link>
          ) : null}
        </div>
      </section>

      <div className="grid gap-5 lg:grid-cols-2">
        <Card labelledBy="attention-title">
          <CardHeader id="attention-title" title="Needs attention" />
          {lots.isPending || summaryLoading ? (
            <div className="flex flex-col gap-3" role="status">
              <span className="sr-only">Loading…</span>
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </div>
          ) : attention.length === 0 ? (
            <div className="flex items-center gap-3 rounded-lg bg-emerald-50 px-3 py-3 text-emerald-900" data-testid="attention-clear">
              <Icon name="checkCircle" className="size-6 text-emerald-700" />
              <span>
                <span className="block font-semibold">All caught up</span>
                <span className="block text-sm">No unsaved drafts, failed recordings or lots waiting to settle.</span>
              </span>
            </div>
          ) : (
            <ul className="-mx-2 flex flex-col">
              {attention.map((a) => (
                <AttentionRow key={a.key} item={a} />
              ))}
            </ul>
          )}
        </Card>

        <Card labelledBy="activity-title">
          <CardHeader id="activity-title" title="Recent activity" action={<TextLink to={ws.path("lots")}>All lots</TextLink>} />
          {lots.isPending ? (
            <SkeletonList rows={3} label="Loading recent activity…" />
          ) : lots.isError ? (
            <Alert tone="error">{lots.error.message}</Alert>
          ) : activity.length === 0 ? (
            <EmptyState compact icon="clock" title="Nothing recorded yet">
              Arrivals, sales, statements and alerts will appear here as you work.
            </EmptyState>
          ) : (
            <ul className="-mx-2 flex flex-col divide-y divide-line">
              {activity.map((item) => (
                <ActivityRow key={item.key} item={item} />
              ))}
            </ul>
          )}
        </Card>
      </div>
    </div>
  );
}
