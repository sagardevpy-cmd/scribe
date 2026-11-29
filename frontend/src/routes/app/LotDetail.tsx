import { Link, useParams } from "react-router";
import { isApiError } from "../../api/client";
import type { Lot } from "../../api/types";
import { sumDecimals } from "../../components/app/dashboard";
import { LenaDenaAmount } from "../../components/app/LenaDenaAmount";
import { Alert, Amount, KeyValues, Loading, PageHeader, RefBadge, StatTile, StatusPill } from "../../components/ui";
import { negatePaise, useScopedActivity, type ActivityItem } from "../../features/views/activity";
import { SpeakEntry } from "../../features/views/parts";
import { RecordHistory } from "../../features/views/RecordHistory";
import { SpeakButton } from "../../features/voice/SpeakButton";
import { formatQuantity } from "../../lib/decimal";
import { formatDateTime } from "../../lib/format";
import { absPaise } from "../../lib/money";
import { useLot } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";

function totalQuantity(items: readonly ActivityItem[], kind: string): string | null {
  const qs = items.filter((i) => i.kind === kind && !i.reversed && i.quantity).map((i) => i.quantity as string);
  return qs.length ? sumDecimals(qs) : null;
}

function soldShare(lot: Lot): number {
  const r = Number(lot.received_quantity);
  const a = Number(lot.available_quantity);
  if (!Number.isFinite(r) || r <= 0 || !Number.isFinite(a)) return 0;
  return Math.min(100, Math.max(0, Math.round(((r - a) / r) * 100)));
}

const SETTLEMENT_ROWS: [string, string][] = [
  ["gross_paise", "Sales value"],
  ["farmer_fee_paise", "Commission"],
  ["labour_paise", "Labour"],
  ["transport_paise", "Transport"],
  ["recovery_paise", "Advance recovered"],
];

function SettlementSummary({ item }: { item: ActivityItem }) {
  const ws = useWorkspace();
  const d = item.detail;
  const money = (k: string) => (typeof d[k] === "string" ? absPaise(d[k]) : null);
  const rows = SETTLEMENT_ROWS.flatMap(([k, label]) => {
    const v = money(k);
    return v && v !== "0" ? [{ label, value: <Amount paise={v} size="sm" /> }] : [];
  });
  const net = typeof d["net_paise"] === "string" && /^-?\d+$/.test(d["net_paise"]) ? d["net_paise"] : null;
  return (
    <section aria-labelledby="lot-settlement-title" className="rounded-xl border border-line bg-white p-4 shadow-card" data-testid="lot-settlement">
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="lot-settlement-title" className="text-lg font-semibold text-stone-900">
          Settlement <span lang="hi" className="text-base font-medium text-stone-600">हिसाब</span>
        </h2>
        <span className="text-sm text-stone-600">{formatDateTime(item.at)}</span>
      </div>
      <KeyValues items={[...rows, ...(net ? [{ label: "Net with the farmer", value: <LenaDenaAmount toUsPaise={negatePaise(net)} testId="lot-settlement-net" /> }] : [])]} />
      {item.draft_id ? (
        <Link to={ws.path(`drafts/${item.draft_id}`)} className="mt-2 inline-flex min-h-11 items-center font-semibold text-brand-900 underline underline-offset-4">
          Open the settlement receipt{item.receipt_ref ? ` ${item.receipt_ref}` : ""}
        </Link>
      ) : null}
      {item.reversed ? <p className="mt-1 text-sm font-semibold text-accent-800">This settlement was later corrected.</p> : null}
    </section>
  );
}

function Deliveries({ lot }: { lot: Lot }) {
  return (
    <section aria-labelledby="arrivals-title" className="rounded-xl border border-line bg-white p-4 shadow-card">
      <h2 id="arrivals-title" className="text-lg font-semibold text-stone-900">
        Deliveries
      </h2>
      {lot.arrivals.length === 0 ? (
        <p className="text-stone-700">No confirmed deliveries yet.</p>
      ) : (
        <ol className="divide-y divide-line">
          {lot.arrivals.map((a, i) => (
            <li key={a.id} className="flex items-baseline justify-between gap-3 py-2">
              <span>
                <span className="font-semibold">Delivery {i + 1}</span>
                <span className="block text-sm text-stone-600">
                  {formatDateTime(a.confirmed_at)} · receipt {a.receipt_ref}
                </span>
              </span>
              <span className="tabular text-lg font-semibold">{formatQuantity(a.quantity, lot.unit)}</span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

function LotView({ lot }: { lot: Lot }) {
  const ws = useWorkspace();
  const history = useScopedActivity(ws.workspaceId, { lot_id: lot.id });
  const items = history.data ?? [];
  const sold = totalQuantity(items, "sale");
  const returned = totalQuantity(items, "return");
  const settlement = [...items].reverse().find((i) => i.kind === "settlement");
  const isOpen = lot.status === "open";
  const came = lot.arrivals[0]?.confirmed_at ?? lot.created_at;

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        back={{ to: ws.path("lots"), label: "Lots" }}
        title={
          <span className="flex flex-wrap items-center gap-2">
            {lot.crop} <RefBadge>{lot.short_ref}</RefBadge>
          </span>
        }
        subtitle={
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span>
              From{" "}
              <Link to={ws.path(`parties/${lot.farmer.id}`)} className="font-semibold text-brand-900 underline underline-offset-4">
                {lot.farmer.display_name}
              </Link>{" "}
              ({lot.farmer.short_ref}) · came {formatDateTime(came)}
            </span>
            <StatusPill status={lot.status} testId="lot-status" />
          </span>
        }
      />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <StatTile
          label="Left to sell"
          icon="box"
          value={
            <span className="tabular text-brand-800" data-testid="lot-detail-available">
              {formatQuantity(lot.available_quantity, lot.unit)}
            </span>
          }
          sub={
            <span className="mt-1 block h-1.5 overflow-hidden rounded-full bg-stone-100" aria-hidden="true">
              <span className="block h-full rounded-full bg-brand-600" style={{ width: `${soldShare(lot)}%` }} />
            </span>
          }
        />
        <StatTile label="Came in" icon="truck" tone="neutral" value={<span className="tabular">{formatQuantity(lot.received_quantity, lot.unit)}</span>} sub={lot.arrivals.length > 1 ? `${lot.arrivals.length} deliveries` : "1 delivery"} />
        <StatTile label="Sold" icon="cart" tone="success" loading={history.isPending} value={<span className="tabular">{sold ? formatQuantity(sold, lot.unit) : "—"}</span>} testId="lot-sold" />
        <StatTile label="Returned" icon="undo" tone="neutral" loading={history.isPending} value={<span className="tabular">{returned ? formatQuantity(returned, lot.unit) : "—"}</span>} testId="lot-returned" />
      </div>

      <section aria-labelledby="lot-speak-title" className="rounded-xl border border-brand-200 bg-brand-50/60 p-4">
        <h2 id="lot-speak-title" className="font-semibold text-stone-900">
          {lot.status === "closed" ? "This lot is closed. Need its patti? Say it." : "Something happened with this lot? Say it."}
        </h2>
        {lot.status !== "closed" ? (
          <p className="mt-0.5 text-sm text-stone-700">
            For example “{lot.farmer.display_name.split(" ")[0]} ka {lot.crop.toLowerCase()}, 10 {lot.unit}, Salim bhai, udhaar”, “5 {lot.unit} wapas kar do” or “lot settle karo”.
          </p>
        ) : null}
        <div className="mt-3 flex flex-wrap items-start gap-2">
          <SpeakButton hint={lot.status === "closed" ? "patti" : isOpen ? "sale" : "settle"} label={`Speak about lot ${lot.short_ref}`} />
          {lot.status !== "closed" && ws.can("record_arrivals") ? <SpeakEntry hint="return" label="Return or carry" size="sm" /> : null}
          {lot.status !== "closed" && isOpen && ws.can("settle") ? <SpeakEntry hint="settle" label="Settle" size="sm" /> : null}
        </div>
      </section>

      {settlement ? <SettlementSummary item={settlement} /> : null}

      <RecordHistory scope={{ lot_id: lot.id }} title="Everything on this lot" emptyText="Nothing recorded on this lot yet." fallback={<Deliveries lot={lot} />} />

      <Link to={ws.path(`statements?lot=${encodeURIComponent(lot.id)}`)} className="inline-flex min-h-11 items-center self-start font-semibold text-brand-900 underline underline-offset-4">
        Lot pattis issued for this lot
      </Link>
    </div>
  );
}

export function LotDetail() {
  const { lotId = "" } = useParams();
  const ws = useWorkspace();
  const lot = useLot(ws.workspaceId, lotId);

  if (lot.isPending) return <Loading label="Loading lot…" />;
  if (lot.isError) {
    return (
      <>
        <PageHeader title="Lot" back={{ to: ws.path("lots"), label: "Lots" }} />
        <Alert tone="error">{isApiError(lot.error, "not_found") ? "This lot does not exist in this business." : lot.error.message}</Alert>
      </>
    );
  }
  return <LotView lot={lot.data} />;
}
