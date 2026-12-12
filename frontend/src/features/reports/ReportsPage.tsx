import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { documentKeys, documentsApi, exportPath, fetchBlob, saveBlob, type ExportName, type ReportName, type ReportResult } from "../../api/documents";
import { Alert, Button, Card, Loading, PageTitle, SelectField, TextField } from "../../components/ui";
import { formatQuantity } from "../../lib/decimal";
import { formatDate, todayInKolkata } from "../../lib/format";
import { formatBalanceForKey } from "../../components/app/balance";
import { isPaiseString } from "../../lib/money";
import { useWorkspace } from "../../state/workspace";

const REPORTS: { value: ReportName; label: string }[] = [
  { value: "day-summary", label: "Day summary" },
  { value: "buyer-dues", label: "Buyer dues" },
  { value: "farmer-payables", label: "Farmer payables and advances" },
  { value: "lot-stock", label: "Lot stock" },
  { value: "commission", label: "Commission" },
  { value: "cash-position", label: "Cash position" },
];

const EXPORTS: { value: ExportName; label: string }[] = [
  { value: "sales", label: "Sales" },
  { value: "payments", label: "Payments" },
  { value: "journal", label: "Journal (all entries)" },
  { value: "buyer-dues", label: "Buyer dues" },
  { value: "farmer-payables", label: "Farmer payables" },
  { value: "lot-stock", label: "Lot stock" },
  { value: "commission", label: "Commission" },
  { value: "cash-position", label: "Cash position" },
];

const HIDDEN = new Set(["report", "excludes_drafts", "party_id", "lot_id", "id", "debt_id", "advance_id"]);

function humanKey(key: string): string {
  const s = key.replace(/_paise$/, "").replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return Boolean(v) && typeof v === "object" && !Array.isArray(v);
}

function scalar(key: string, value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") return String(value);
  if (typeof value === "string") {
    if (key.endsWith("_paise") && isPaiseString(value)) return formatBalanceForKey(key, value);
    if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return formatDate(value);
    if (/quantity|remaining/.test(key)) return formatQuantity(value);
    return value;
  }
  return JSON.stringify(value);
}

function isScalar(v: unknown): boolean {
  return v === null || ["string", "number", "boolean"].includes(typeof v);
}

function Table({ rows, label }: { rows: Record<string, unknown>[]; label: string }) {
  const columns = Array.from(new Set(rows.flatMap((r) => Object.keys(r)))).filter((k) => !HIDDEN.has(k) && rows.some((r) => isScalar(r[k])));
  return (
    <div className="focus-ring mt-2 overflow-x-auto rounded-control border border-line bg-white" tabIndex={0} role="region" aria-label={label}>
      <table className="w-full border-collapse text-left text-sm">
        <caption className="sr-only">{label}</caption>
        <thead>
          <tr className="border-b border-line bg-surface-muted text-xs tracking-wide text-stone-600 uppercase">
            {columns.map((c) => (
              <th key={c} scope="col" className="px-3 py-2.5 font-semibold whitespace-nowrap">
                {humanKey(c)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className="border-b border-line align-top last:border-b-0 even:bg-surface-muted/60">
              {columns.map((c) => (
                <td key={c} className="tabular px-3 py-2.5">
                  {scalar(c, r[c])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Section({ data, depth = 0 }: { data: Record<string, unknown>; depth?: number }) {
  const entries = Object.entries(data).filter(([k]) => !HIDDEN.has(k));
  const scalars = entries.filter(([, v]) => isScalar(v));
  const nested = entries.filter(([, v]) => !isScalar(v));
  const Heading = depth === 0 ? "h3" : "h4";
  return (
    <div className="flex flex-col gap-3">
      {scalars.length ? (
        <dl className="divide-y divide-line">
          {scalars.map(([k, v]) => (
            <div key={k} className="flex flex-wrap items-baseline justify-between gap-x-4 py-2.5">
              <dt className="text-stone-600">{humanKey(k)}</dt>
              <dd className="tabular min-w-0 text-right font-semibold break-words text-stone-900">{scalar(k, v)}</dd>
            </div>
          ))}
        </dl>
      ) : null}
      {nested.length ? (
        <div className={depth === 0 ? "grid items-start gap-3 lg:grid-cols-2" : "flex flex-col gap-3"}>
          {nested.map(([k, v]) => {
            if (Array.isArray(v)) {
              const rows = v.filter(isRecord);
              return (
                <div key={k}>
                  <Heading className="flex items-center gap-2 font-bold text-stone-900">
                    <span aria-hidden="true" className="h-4 w-1 rounded-full bg-gradient-to-b from-brand-500 to-accent-500" />
                    {humanKey(k)}
                  </Heading>
                  {rows.length ? <Table rows={rows} label={humanKey(k)} /> : <p className="mt-1 text-stone-700">None.</p>}
                </div>
              );
            }
            if (isRecord(v)) {
              return (
                <div key={k} className={depth === 0 ? "rounded-card border border-line bg-surface-muted p-3.5 sm:p-4" : "rounded-control bg-white px-3 py-2 ring-1 ring-line ring-inset"}>
                  <Heading className={depth === 0 ? "flex items-center gap-2 font-bold text-stone-900" : "pt-1 text-sm font-bold tracking-wide text-brand-800 uppercase"}>
                    {depth === 0 ? <span aria-hidden="true" className="h-4 w-1 rounded-full bg-gradient-to-b from-brand-500 to-accent-500" /> : null}
                    {humanKey(k)}
                  </Heading>
                  <Section data={v} depth={depth + 1} />
                </div>
              );
            }
            return null;
          })}
        </div>
      ) : null}
    </div>
  );
}

export function ReportsPage() {
  const ws = useWorkspace();
  const [report, setReport] = useState<ReportName>("day-summary");
  const [date, setDate] = useState(todayInKolkata());
  const [exportName, setExportName] = useState<ExportName>("sales");
  const [from, setFrom] = useState(todayInKolkata());
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const q = useQuery({
    queryKey: documentKeys.report(ws.workspaceId, report, date),
    queryFn: () => documentsApi.report(ws.workspaceId, report, { date }),
  });
  const label = REPORTS.find((r) => r.value === report)?.label ?? report;

  async function doExport() {
    setExporting(true);
    setExportError(null);
    try {
      const { blob, filename } = await fetchBlob(exportPath(exportName, { from, to: date }), ws.workspaceId);
      saveBlob(blob, filename ?? `${exportName}-${from}-${date}.csv`);
    } catch (e) {
      setExportError(e instanceof Error ? e.message : "Export failed.");
    } finally {
      setExporting(false);
    }
  }

  return (
    <>
      <PageTitle sub="Built only from saved entries. Drafts are never counted.">Reports</PageTitle>
      <div className="grid gap-3 sm:grid-cols-2">
        <SelectField id="report-name" label="Report" value={report} onChange={(e) => setReport(e.target.value as ReportName)} options={REPORTS} />
        <TextField id="report-date" type="date" label="Date" value={date} max={todayInKolkata()} onChange={(e) => setDate(e.target.value)} />
      </div>
      <Card className="mt-4" labelledBy="report-title">
        <h2 id="report-title" className="text-lg font-bold">
          {label} · {formatDate(date)}
        </h2>
        <div aria-hidden="true" className="mt-3 h-px bg-gradient-to-r from-brand-200 via-line to-transparent" />
        {q.isPending ? <Loading label="Loading report…" /> : q.isError ? <Alert tone="error">{q.error.message}</Alert> : <ReportBody data={q.data} />}
      </Card>
      <Card className="mt-4" labelledBy="export-title">
        <h2 id="export-title" className="text-lg font-bold">
          Export CSV
        </h2>
        <div className="mt-2 grid gap-3 sm:grid-cols-2">
          <SelectField id="export-name" label="What to export" value={exportName} onChange={(e) => setExportName(e.target.value as ExportName)} options={EXPORTS} />
          <TextField id="export-from" type="date" label="From" value={from} max={date} onChange={(e) => setFrom(e.target.value)} hint={`Up to ${formatDate(date)}`} />
        </div>
        {exportError ? (
          <div className="mt-2">
            <Alert tone="error">{exportError}</Alert>
          </div>
        ) : null}
        <Button variant="secondary" className="mt-3" onClick={() => void doExport()} loading={exporting} loadingText="Exporting…" data-testid="export-csv">
          Download CSV
        </Button>
      </Card>
    </>
  );
}

function ReportBody({ data }: { data: ReportResult }) {
  const incomplete = data["opening_incomplete"] === true;
  const warning = typeof data["warning"] === "string" ? data["warning"] : null;
  const rest = Object.fromEntries(Object.entries(data).filter(([k]) => k !== "warning" && k !== "opening_incomplete"));
  return (
    <div className="mt-2 flex flex-col gap-3" data-testid="report-body">
      {incomplete ? (
        <Alert tone="warning" live={false} title="Opening cash not verified">
          {warning ?? "The starting cash balance is not recorded, so this cash position is incomplete. It is not certified as zero."}
        </Alert>
      ) : null}
      <Section data={rest} />
    </div>
  );
}
