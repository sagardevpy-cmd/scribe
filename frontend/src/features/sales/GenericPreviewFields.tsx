import type { Draft } from "../../api/types";
import { Card, RefBadge } from "../../components/ui";
import { formatQuantity } from "../../lib/decimal";
import { formatDate } from "../../lib/format";
import { isPaiseString } from "../../lib/money";
import { SafeAmount } from "./previewKit";

const SKIP = new Set(["summary", "effects", "journal_lines", "warnings", "missing_fields", "candidates"]);

function label(key: string): string {
  const s = key.replace(/_paise$/, "").replace(/_id$/, "").replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function render(key: string, value: unknown): React.ReactNode {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") return String(value);
  if (typeof value === "string") {
    if (key.endsWith("_paise") && isPaiseString(value)) return <SafeAmount k={key} value={value} size="sm" />;
    if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return formatDate(value);
    if (/quantity|stock/.test(key)) return <span className="tabular">{formatQuantity(value)}</span>;
    return value;
  }
  if (Array.isArray(value)) {
    if (value.every((v) => typeof v === "string")) return value.join(", ");
    return `${value.length} item${value.length === 1 ? "" : "s"}`;
  }
  if (typeof value === "object") {
    const o = value as Record<string, unknown>;
    const name = typeof o["display_name"] === "string" ? o["display_name"] : typeof o["label"] === "string" ? o["label"] : typeof o["crop"] === "string" ? o["crop"] : null;
    const ref = typeof o["short_ref"] === "string" ? o["short_ref"] : typeof o["ref"] === "string" ? o["ref"] : null;
    if (name || ref) {
      return (
        <span className="inline-flex flex-wrap items-center justify-end gap-2">
          {name}
          {ref ? <RefBadge>{ref}</RefBadge> : null}
        </span>
      );
    }
    return null;
  }
  return null;
}

/** Shows preview fields of draft kinds that have no dedicated card, so nothing on the preview is hidden from the reviewer. */
export function GenericPreviewFields({ draft }: { draft: Draft }) {
  const rows = Object.entries(draft.preview)
    .filter(([k]) => !SKIP.has(k))
    .map(([k, v]) => [k, render(k, v)] as const)
    .filter(([, node]) => node !== null);
  if (!rows.length) return null;
  return (
    <Card labelledBy="generic-preview-title">
      <h2 id="generic-preview-title" className="text-lg font-bold">
        Details
      </h2>
      <dl className="divide-y divide-stone-200" data-testid="generic-preview">
        {rows.map(([k, node]) => (
          <div key={k} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 py-2">
            <dt className="text-stone-600">{label(k)}</dt>
            <dd className="min-w-0 text-right font-semibold break-words">{node}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}
