import { useState } from "react";
import { Alert, Amount, PageHeader, SkeletonList, StatTile } from "../../components/ui";
import { useWorkspace } from "../../state/workspace";
import { LenaDenaAmount } from "../../components/app/LenaDenaAmount";
import { moneyOutPaise, negatePaise, useActivity, type ActivityItem } from "./activity";
import { longDate, useDayParam } from "./day";
import { ActivityLine, DayPicker, FilterPills, LiveNote, SpeakEntry, VoiceEmpty } from "./parts";

type MoneyFilter = "all" | "collection" | "payout" | "advance" | "cost_payment" | "settlement";

const FILTERS: { value: MoneyFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "collection", label: "Collected" },
  { value: "payout", label: "Paid to farmers" },
  { value: "advance", label: "Advances" },
  { value: "cost_payment", label: "Costs" },
  { value: "settlement", label: "Settlements" },
];

function matches(item: ActivityItem, filter: MoneyFilter): boolean {
  return filter === "all" || item.kind === filter;
}

export function MoneyPage() {
  const ws = useWorkspace();
  const [date, setDate, isToday] = useDayParam();
  const [filter, setFilter] = useState<MoneyFilter>("all");
  const activity = useActivity(ws.workspaceId, date, "money");
  const all = (activity.data?.items ?? []).filter((i) => i.group === "money");
  const items = all.filter((i) => matches(i, filter));
  const t = activity.data?.totals;
  const canSpeak = ws.can("record_payments");
  const loading = activity.isPending;

  return (
    <>
      <PageHeader
        title="Money"
        subtitle={
          <>
            <span lang="hi">लेन-देन</span> · {longDate(date)}
          </>
        }
        actions={canSpeak && isToday ? <SpeakEntry hint="payment" label="Speak a payment" /> : null}
      />
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <DayPicker date={date} onChange={setDate} id="money-date" />
        <LiveNote fetching={activity.isFetching} updatedAt={activity.dataUpdatedAt} />
      </div>

      <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-3" data-testid="money-totals">
        <StatTile label="Collected" icon="arrowDown" tone="success" loading={loading} value={<Amount paise={t?.collections_paise ?? "0"} size="lg" />} sub="From buyers" testId="money-total-in" />
        <StatTile
          label="Paid out"
          icon="arrowUp"
          tone="warning"
          loading={loading}
          value={<Amount paise={t ? moneyOutPaise(t) : "0"} size="lg" />}
          sub="Payouts, advances and costs"
          testId="money-total-out"
        />
        <StatTile label="Paid to farmers" icon="users" tone="neutral" loading={loading} value={<Amount paise={t?.payouts_paise ?? "0"} size="lg" />} testId="money-total-payouts" />
        <StatTile label="Advances given" icon="wallet" tone="accent" loading={loading} value={<Amount paise={t?.advances_paise ?? "0"} size="lg" />} testId="money-total-advances" />
        <StatTile label="Labour and transport" icon="truck" tone="neutral" loading={loading} value={<Amount paise={t?.costs_paise ?? "0"} size="lg" />} testId="money-total-costs" />
        <StatTile
          label="Settlements"
          icon="scale"
          tone="brand"
          loading={loading}
          value={<span className="tabular">{t?.settlements_count ?? 0}</span>}
          sub={
            t && t.settlements_net_paise !== "0" ? (
              <span className="flex items-baseline justify-between gap-2">
                Net <LenaDenaAmount toUsPaise={negatePaise(t.settlements_net_paise)} size="sm" testId="money-settlements-net" />
              </span>
            ) : (
              "Lots and farmer days settled"
            )
          }
          testId="money-total-settlements"
        />
      </div>

      <div className="mb-3">
        <FilterPills
          label="Show"
          value={filter}
          onChange={setFilter}
          options={FILTERS.map((f) => ({
            ...f,
            count: f.value === "all" ? all.length : all.filter((i) => i.kind === f.value).length,
          }))}
        />
      </div>

      <div aria-live="polite" aria-busy={activity.isFetching}>
        {loading ? (
          <SkeletonList rows={3} label="Loading money…" />
        ) : activity.isError && !activity.data ? (
          <Alert tone="error">{activity.error.message}</Alert>
        ) : activity.data && !activity.data.complete ? (
          <Alert tone="info" live={false}>
            This server does not list payments by day yet. Each payment is still saved, and shows in the party&apos;s account history.
          </Alert>
        ) : items.length === 0 ? (
          isToday && canSpeak && filter === "all" ? (
            <VoiceEmpty icon="wallet" title="No money in or out yet today." say="Salim ne 2000 cash diye" hint="payment">
              Or: “Ramesh ko 5000 advance diya”, “Ramesh ka lot settle karo”.
            </VoiceEmpty>
          ) : (
            <div className="rounded-card border border-dashed border-line-strong bg-surface-muted px-5 py-8 text-center text-stone-700">Nothing here for this day.</div>
          )
        ) : (
          <ul className="flex flex-col divide-y divide-line overflow-hidden rounded-card border border-line bg-white px-1 shadow-card animate-fade-up" data-testid="money-list">
            {items.map((item) => (
              <ActivityLine key={item.id} item={item} />
            ))}
          </ul>
        )}
      </div>
    </>
  );
}
