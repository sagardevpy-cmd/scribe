import { ApiError, apiRequest, parseErrorBody } from "./client";
import type { Draft, Language, Timestamp, UUID } from "./types";

export type StatementKind = "lot_patti" | "farmer_daily_patti" | "buyer_statement";

export interface IssueStatementRequest {
  type: StatementKind;
  subject_id: UUID;
  language: Language;
  date?: string;
}

export interface DocumentMeta {
  id: UUID;
  serial: string;
  type: StatementKind | (string & {});
  revision: number;
  predecessor_id: UUID | null;
  subject: { type: "lot" | "party"; id: UUID; ref: string; label: string; date: string | null };
  language: Language | (string & {});
  languages_rendered?: string[];
  status: string | null;
  settlement_status?: string | null;
  totals?: Record<string, unknown> | null;
  created_at: Timestamp;
  source_hash?: string;
  download_url?: string;
}

export type ReportName = "day-summary" | "buyer-dues" | "farmer-payables" | "lot-stock" | "commission" | "cash-position";

export type ReportResult = Record<string, unknown>;

export type ExportName = "journal" | "sales" | "payments" | "lot-stock" | "buyer-dues" | "farmer-payables" | "commission" | "cash-position";

const enc = encodeURIComponent;

function qs(params: Record<string, string | undefined>): string {
  const s = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v) s.set(k, v);
  const out = s.toString();
  return out ? `?${out}` : "";
}

export const documentsApi = {
  issueStatement: (workspaceId: string, body: IssueStatementRequest) =>
    apiRequest<DocumentMeta>("/api/statements", { method: "POST", body, workspaceId }),
  documents: (workspaceId: string, params: { type?: string; subject_id?: string } = {}) =>
    apiRequest<{ items: DocumentMeta[] }>(`/api/documents${qs(params)}`, { workspaceId }),
  createDeliveryDraft: (workspaceId: string, documentId: string, body: DeliveryDraftRequest) =>
    apiRequest<Draft>(`/api/documents/${enc(documentId)}/delivery-drafts`, { method: "POST", body, workspaceId }),
  document: (workspaceId: string, id: string) => apiRequest<DocumentMeta>(`/api/documents/${enc(id)}`, { workspaceId }),
  report: (workspaceId: string, report: ReportName, params: { date?: string; from?: string } = {}) =>
    apiRequest<ReportResult>(`/api/reports/${enc(report)}${qs(params)}`, { workspaceId }),
};

export interface DeliveryDraftRequest {
  destination_phone: string;
  channel?: "whatsapp";
  language?: Language;
}

export const documentKeys = {
  list: (ws: string) => ["workspace", ws, "documents"] as const,
  one: (ws: string, id: string) => ["workspace", ws, "documents", id] as const,
  report: (ws: string, report: string, date: string) => ["workspace", ws, "reports", report, date] as const,
};

export function pdfPath(documentId: string, language?: string): string {
  return `/api/documents/${enc(documentId)}/pdf${qs({ language })}`;
}

export function exportPath(name: ExportName, params: { from?: string; to?: string } = {}): string {
  return `/api/exports/${enc(name)}.csv${qs(params)}`;
}

export async function fetchBlob(path: string, workspaceId: string): Promise<{ blob: Blob; filename: string | null }> {
  let response: Response;
  try {
    response = await fetch(path, { credentials: "include", headers: { "X-Workspace-Id": workspaceId } });
  } catch {
    throw new ApiError(0, "network_error", "Could not reach TradeScribe. Check your connection and try again.");
  }
  if (!response.ok) {
    let body: unknown;
    try {
      body = await response.json();
    } catch {
      body = null;
    }
    throw parseErrorBody(response.status, body);
  }
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const match = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(disposition);
  return { blob: await response.blob(), filename: match?.[1] ? decodeURIComponent(match[1]) : null };
}

export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export const LANGUAGE_OPTIONS: { value: Language; label: string }[] = [
  { value: "hi", label: "हिन्दी (Hindi)" },
  { value: "en", label: "English" },
  { value: "te", label: "తెలుగు (Telugu)" },
  { value: "ta", label: "தமிழ் (Tamil)" },
  { value: "mr", label: "मराठी (Marathi)" },
  { value: "pa", label: "ਪੰਜਾਬੀ (Punjabi)" },
  { value: "bn", label: "বাংলা (Bengali)" },
];

export const STATEMENT_LABELS: Record<StatementKind, string> = {
  lot_patti: "Lot patti",
  farmer_daily_patti: "Farmer daily patti",
  buyer_statement: "Buyer statement",
};
