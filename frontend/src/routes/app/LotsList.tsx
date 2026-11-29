import { useState } from "react";
import { Link } from "react-router";
import type { Lot } from "../../api/types";
import { isZeroDecimal, stockByUnit } from "../../components/app/dashboard";
import { Alert, EmptyState, PageHeader, RefBadge, SkeletonList, StatTile, StatusPill, TextField } from "../../components/ui";
import { FilterPills, SpeakEntry, VoiceEmpty } from "../../features/views/parts";
import { formatQuantity } from "../../lib/decimal";
import { formatDate } from "../../lib/format";
import { useDebounced, useLots } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";

type LotFilter = "open" | "ready_to_close" | "closed" | "all";

function soldShare(lot: Lot): number {
  const r = Number(lot.received_quantity);
  const a = Number(lot.available_quantity);
  if (!Number.isFinite(r) || r <= 0 || !Number.isFinite(a)) return 0;
  return Math.min(100, Math.max(0, Math.round(((r - a) / r) * 100)));
}

function businessDay(ts: string): string {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return "";
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit" }).format(d);
}

function LotRow({ lot }: { lot: Lot }) {
  const ws = useWorkspace();
  const share = soldShare(lot);
  return (
    <li>
      <Link to={ws.path(`lots/${lot.id}`)} className="block rounded-xl border border-line bg-white px-4 py-3 shadow-card hover:border-brand-300" data-testid="lot-card">
        <span className="flex items-start justify-between gap-3">
          <span className="min-w-0">
            <span className="flex flex-wrap items-center gap-2">
              <RefBadge>{lot.short_ref}</RefBadge>
              <span className="font-bold text-stone-900">{lot.crop}</span>
              <StatusPill status={lot.status} />
            </span>
            <span className="mt-0.5 block text-sm text-stone-600">
              {lot.farmer.display_name} · came {formatDate(businessDay(lot.created_at))}
            </span>
          </span>
          <span className="shrink-0 text-right">
            <span className="tabular block text-xl font-bold text-stone-900" data-testid="lot-available">
              {formatQuantity(lot.available_quantity, lot.unit)}
            </span>
            <span className="block text-xs text-stone-600">left of {formatQuantity(lot.received_quantity, lot.unit)}</span>
          </span>
        </span>
        <span className="mt-2 block h-1.5 overflow-hidden rounded-full bg-stone-100" aria-hidden="true">
          <span className="block h-full rounded-full bg-brand-600" style={{ width: `${share}%` }} />
        </span>
      </Link>
    </li>
  );
}

export function LotsList() {
  const ws = useWorkspace();
  const [q, setQ] = useState("");
  const [filter, setFilter] = useState<LotFilter>("open");
  const debounced = useDebounced(q);
  const lots = useLots(ws.workspaceId, debounced);
  const all = lots.data?.items ?? [];
  const items = filter === "all" ? all : all.filter((l) => l.status === filter);
  const openLots = all.filter((l) => l.status === "open" && !isZeroDecimal(l.available_quantity));
  const stock = stockByUnit(openLots);
  const canSpeak = ws.can("record_arrivals");
  const counts = {
    open: all.filter((l) => l.status === "open").length,
    ready_to_close: all.filter((l) => l.status === "ready_to_close").length,
    closed: all.filter((l) => l.status === "closed").length,
  };

  return (
    <>
      <PageHeader title="Lots" subtitle={<span lang="hi">माल · लॉट</span>} actions={canSpeak ? <SpeakEntry hint="arrival" label="Speak an arrival" /> : null} />
      <div className="mb-4">
        <StatTile
          label="Stock on hand"
          icon="box"
          tone="neutral"
          loading={lots.isPending}
          value={
            stock.length === 0 ? (
              <span className="text-stone-500">No stock</span>
            ) : (
              <span className="flex flex-wrap gap-x-4 gap-y-0.5 tabular">
                {stock.map((s) => (
                  <span key={s.unit}>{formatQuantity(s.quantity, s.unit)}</span>
                ))}
              </span>
            )
          }
          sub={openLots.length === 1 ? "In 1 open lot" : `In ${openLots.length} open lots`}
          testId="lots-stock"
        />
      </div>
      <div className="flex flex-col gap-3">
        <TextField label="Search lots" type="search" hint="Lot reference, farmer or crop" value={q} onChange={(e) => setQ(e.target.value)} id="lot-search" autoComplete="off" />
        <FilterPills
          label="Show"
          value={filter}
          onChange={setFilter}
          options={[
            { value: "open", label: "Selling", count: counts.open },
            { value: "ready_to_close", label: "Ready to settle", count: counts.ready_to_close },
            { value: "closed", label: "Closed", count: counts.closed },
            { value: "all", label: "All", count: all.length },
          ]}
        />
      </div>
      <div className="mt-4" aria-live="polite" aria-busy={lots.isFetching}>
        {lots.isPending ? (
          <SkeletonList rows={3} label="Loading lots…" />
        ) : lots.isError ? (
          <Alert tone="error">{lots.error.message}</Alert>
        ) : items.length === 0 ? (
          all.length === 0 && !debounced && canSpeak ? (
            <VoiceEmpty icon="truck" title="No lots yet." say="Aaj Ramesh 40 crate tamatar laaya" hint="arrival" />
          ) : (
            <EmptyState compact icon={debounced ? "search" : "box"} title={debounced ? `No lots match “${debounced}”.` : "No lots in this list."}>
              {debounced ? "Try a different spelling, reference or crop." : "Choose another filter above."}
            </EmptyState>
          )
        ) : (
          <ul className="flex flex-col gap-2">
            {items.map((lot) => (
              <LotRow key={lot.id} lot={lot} />
            ))}
          </ul>
        )}
      </div>
    </>
  );
}
