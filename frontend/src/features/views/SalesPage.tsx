import { Link } from "react-router";
import { Alert, Amount, PageHeader, SkeletonList, StatTile } from "../../components/ui";
import { Avatar } from "../../components/records/Avatar";
import { formatQuantity } from "../../lib/decimal";
import { formatTime } from "../../lib/format";
import { absPaise } from "../../lib/money";
import { useWorkspace } from "../../state/workspace";
import { useActivity, type ActivityItem } from "./activity";
import { longDate, useDayParam } from "./day";
import { itemLink, modeLabel } from "./describe";
import { DayPicker, LiveNote, SpeakEntry, VoiceEmpty } from "./parts";

function rateText(s: ActivityItem): string {
  if (!s.rate_rupees) return "—";
  const unit = s.price_unit ?? s.unit;
  return `₹${s.rate_rupees}${unit ? ` / ${unit}` : ""}`;
}

function buyerOf(s: ActivityItem) {
  return s.counterparty ?? (s.party?.role === "buyer" ? s.party : null);
}

function farmerOf(s: ActivityItem) {
  return s.counterparty ? s.party : null;
}

function SaleCard({ sale }: { sale: ActivityItem }) {
  const ws = useWorkspace();
  const to = itemLink(ws, sale);
  const buyer = buyerOf(sale);
  const farmer = farmerOf(sale);
  const inner = (
    <>
      <div className="flex items-start justify-between gap-3">
        <Avatar name={buyer?.display_name ?? sale.summary ?? "Sale"} tone={buyer ? "buyer" : "neutral"} size="sm" />
        <div className="min-w-0 flex-1">
          <p className="font-semibold break-words text-stone-900">{buyer?.display_name ?? sale.summary ?? "Sale"}</p>
          <p className="text-sm text-stone-600">{[sale.lot ? `Lot ${sale.lot.short_ref}` : null, sale.lot?.crop, farmer ? `from ${farmer.display_name}` : null].filter(Boolean).join(" · ")}</p>
        </div>
        <div className="shrink-0 text-right">
          <p className="tabular font-bold whitespace-nowrap">{sale.amount_paise ? <Amount paise={absPaise(sale.amount_paise)} size="sm" /> : "—"}</p>
          <p className="text-xs text-stone-600">{sale.fee_only ? "Fee-only" : (modeLabel(sale.mode) ?? "")}</p>
        </div>
      </div>
      <p className="mt-2 rounded-lg bg-surface-muted px-2.5 py-1.5 text-sm text-stone-700 tabular">
        {formatQuantity(sale.quantity, sale.unit)} at {rateText(sale)} · {formatTime(sale.at)}
        {sale.reversed ? <span className="ml-1 font-semibold text-accent-800">(corrected)</span> : null}
      </p>
    </>
  );
  const cls = "block rounded-card border border-line bg-white px-3.5 py-3 shadow-card sm:px-4";
  return (
    <li data-testid="sale-row">
      {to ? (
        <Link to={to} className={`${cls} lift press focus-ring transition-colors hover:border-brand-300`}>
          {inner}
        </Link>
      ) : (
        <div className={cls}>{inner}</div>
      )}
    </li>
  );
}

function SalesTable({ sales }: { sales: ActivityItem[] }) {
  const ws = useWorkspace();
  return (
    <div className="overflow-hidden rounded-card border border-line bg-white shadow-card">
      <table className="w-full text-left">
        <caption className="sr-only">Sales for the day</caption>
        <thead className="border-b border-line bg-surface-muted text-xs tracking-wide text-stone-600 uppercase">
          <tr>
            <th scope="col" className="px-4 py-2.5 font-semibold">
              Time
            </th>
            <th scope="col" className="px-4 py-2.5 font-semibold">
              Buyer
            </th>
            <th scope="col" className="px-4 py-2.5 font-semibold">
              Lot
            </th>
            <th scope="col" className="px-4 py-2.5 text-right font-semibold">
              Quantity
            </th>
            <th scope="col" className="px-4 py-2.5 text-right font-semibold">
              Rate
            </th>
            <th scope="col" className="px-4 py-2.5 text-right font-semibold">
              Amount
            </th>
            <th scope="col" className="px-4 py-2.5 font-semibold">
              Mode
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {sales.map((s) => {
            const to = itemLink(ws, s);
            const buyer = buyerOf(s);
            const farmer = farmerOf(s);
            return (
              <tr key={s.id} className="align-top transition-colors odd:bg-white even:bg-surface-muted/60 hover:bg-brand-50/60" data-testid="sale-row">
                <td className="px-4 py-3 text-sm text-stone-600 tabular">{formatTime(s.at)}</td>
                <td className="px-4 py-3 font-semibold">
                  {to ? (
                    <Link to={to} className="text-brand-900 underline-offset-4 hover:underline">
                      {buyer?.display_name ?? s.summary ?? "Sale"}
                    </Link>
                  ) : (
                    (buyer?.display_name ?? s.summary ?? "Sale")
                  )}
                  {s.reversed ? <span className="ml-1 text-sm font-semibold text-accent-800">(corrected)</span> : null}
                </td>
                <td className="px-4 py-3 text-sm">
                  {s.lot ? (
                    <Link to={ws.path(`lots/${s.lot.id}`)} className="font-semibold text-brand-900 underline-offset-4 hover:underline">
                      {s.lot.short_ref} {s.lot.crop}
                    </Link>
                  ) : (
                    "—"
                  )}
                  {farmer ? <span className="block text-stone-600">{farmer.display_name}</span> : null}
                </td>
                <td className="px-4 py-3 text-right tabular">{formatQuantity(s.quantity, s.unit)}</td>
                <td className="px-4 py-3 text-right tabular">{rateText(s)}</td>
                <td className="px-4 py-3 text-right font-bold">{s.amount_paise ? <Amount paise={absPaise(s.amount_paise)} size="sm" /> : "—"}</td>
                <td className="px-4 py-3 text-sm">{s.fee_only ? "Fee-only" : (modeLabel(s.mode) ?? "—")}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function SalesPage() {
  const ws = useWorkspace();
  const [date, setDate, isToday] = useDayParam();
  const activity = useActivity(ws.workspaceId, date, "sale");
  const sales = (activity.data?.items ?? []).filter((i) => i.kind === "sale");
  const totals = activity.data?.totals;
  const credit = sales.filter((s) => s.mode === "credit" && !s.reversed).length;
  const canSpeak = ws.can("record_sales");

  return (
    <>
      <PageHeader
        title="Sales"
        subtitle={
          <>
            <span lang="hi">बिक्री</span> · {longDate(date)}
          </>
        }
        actions={canSpeak && isToday ? <SpeakEntry hint="sale" label="Speak a sale" /> : null}
      />
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <DayPicker date={date} onChange={setDate} id="sales-date" />
        <LiveNote fetching={activity.isFetching} updatedAt={activity.dataUpdatedAt} />
      </div>

      <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-3" data-testid="sales-totals">
        <StatTile
          label="Sales value"
          icon="cart"
          loading={activity.isPending}
          value={<Amount paise={totals?.sales_gross_paise ?? "0"} size="lg" />}
          sub={`${totals?.sales_count ?? 0} sales`}
          testId="sales-total-value"
        />
        <StatTile
          label="Quantity sold"
          icon="box"
          tone="neutral"
          loading={activity.isPending}
          value={
            totals && totals.quantity_sold.length > 0 ? (
              <span className="flex flex-wrap gap-x-3 tabular">
                {totals.quantity_sold.map((q) => (
                  <span key={q.unit}>{formatQuantity(q.quantity, q.unit)}</span>
                ))}
              </span>
            ) : (
              <span className="text-stone-500">None</span>
            )
          }
          testId="sales-total-quantity"
        />
        <StatTile label="On udhaar" icon="clock" tone="accent" loading={activity.isPending} value={<span className="tabular">{credit}</span>} sub="Sales on credit" testId="sales-total-credit" />
      </div>

      <div aria-live="polite" aria-busy={activity.isFetching}>
        {activity.isPending ? (
          <SkeletonList rows={3} label="Loading sales…" />
        ) : activity.isError && !activity.data ? (
          <Alert tone="error">{activity.error.message}</Alert>
        ) : activity.data && !activity.data.complete ? (
          <Alert tone="info" live={false}>
            This server does not list sales by day yet. Each sale is still saved, and shows on its lot and buyer pages.
          </Alert>
        ) : sales.length === 0 ? (
          isToday && canSpeak ? (
            <VoiceEmpty icon="cart" title="No sales yet today." say="Ramesh ka tamatar, barah crate, teen sau chalees, Salim bhai, udhaar" hint="sale" />
          ) : (
            <div className="rounded-card border border-dashed border-line-strong bg-surface-muted px-5 py-8 text-center text-stone-700">No sales on this day.</div>
          )
        ) : (
          <>
            <p className="sr-only">{sales.length} sales</p>
            <ul className="flex flex-col gap-2.5 lg:hidden">
              {sales.map((s) => (
                <SaleCard key={s.id} sale={s} />
              ))}
            </ul>
            <div className="hidden lg:block">
              <SalesTable sales={sales} />
            </div>
          </>
        )}
      </div>
    </>
  );
}
