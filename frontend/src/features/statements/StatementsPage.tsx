import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import { isApiError } from "../../api/client";
import { queryKeys } from "../../api/endpoints";
import {
  documentKeys,
  documentsApi,
  fetchBlob,
  LANGUAGE_OPTIONS,
  pdfPath,
  saveBlob,
  STATEMENT_LABELS,
  type DocumentMeta,
  type StatementKind,
} from "../../api/documents";
import type { Language } from "../../api/types";
import { Alert, Button, Card, Loading, PageTitle, RefBadge, TextField } from "../../components/ui";
import { formatDate, formatDateTime } from "../../lib/format";
import { useWhatsAppEnabled } from "../../state/session";
import { useWorkspace } from "../../state/workspace";
import { SpeakButton } from "../voice/SpeakButton";

export function StatementsPage() {
  return (
    <>
      <PageTitle sub="Pattis and statements are made from saved entries only. Printing or downloading never changes money.">Statements</PageTitle>
      <Card labelledBy="issue-title">
        <h2 id="issue-title" className="text-lg font-bold">
          Issue a statement by voice
        </h2>
        <p className="mt-1 text-stone-700">Say which patti or statement you need, and in which language. It appears here and in the assistant.</p>
        <SpeakButton hint="patti" className="mt-3" />
      </Card>
      <DocumentList />
    </>
  );
}

function DocumentActions({ doc }: { doc: DocumentMeta }) {
  const ws = useWorkspace();
  const whatsappEnabled = useWhatsAppEnabled();
  const [busy, setBusy] = useState<"download" | "print" | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function run(action: "download" | "print") {
    setBusy(action);
    setError(null);
    try {
      const { blob, filename } = await fetchBlob(pdfPath(doc.id, doc.language), ws.workspaceId);
      if (action === "download") saveBlob(blob, filename ?? `${doc.serial}-r${doc.revision}-${doc.language}.pdf`);
      else {
        const url = URL.createObjectURL(blob);
        const frame = document.createElement("iframe");
        frame.style.position = "fixed";
        frame.style.width = "0";
        frame.style.height = "0";
        frame.style.border = "0";
        frame.title = "Print statement";
        frame.src = url;
        frame.onload = () => {
          try {
            frame.contentWindow?.focus();
            frame.contentWindow?.print();
          } catch {
            window.open(url, "_blank", "noopener");
          }
          window.setTimeout(() => {
            frame.remove();
            URL.revokeObjectURL(url);
          }, 60_000);
        };
        document.body.appendChild(frame);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not get the PDF.");
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-col gap-2 sm:flex-row">
        <Button variant="secondary" onClick={() => void run("download")} loading={busy === "download"} loadingText="Downloading…" data-testid="download-pdf">
          Download PDF
        </Button>
        <Button variant="secondary" onClick={() => void run("print")} loading={busy === "print"} loadingText="Opening…">
          Print
        </Button>
      </div>
      {error ? <Alert tone="error">{error}</Alert> : null}
      {whatsappEnabled && (doc.type === "lot_patti" || doc.type === "farmer_daily_patti") ? <SendToFarmer doc={doc} /> : null}
    </div>
  );
}

function DocumentList() {
  const ws = useWorkspace();
  const docs = useQuery({ queryKey: documentKeys.list(ws.workspaceId), queryFn: () => documentsApi.documents(ws.workspaceId) });
  return (
    <Card className="mt-4" labelledBy="docs-title">
      <h2 id="docs-title" className="text-lg font-bold">
        Issued statements
      </h2>
      {docs.isPending ? (
        <Loading label="Loading statements…" />
      ) : docs.isError ? (
        <Alert tone="error">{docs.error.message}</Alert>
      ) : docs.data.items.length === 0 ? (
        <p className="text-stone-700">No statements issued yet.</p>
      ) : (
        <ul className="divide-y divide-stone-200" data-testid="document-list">
          {docs.data.items.map((d) => (
            <li key={d.id} className="flex flex-col gap-2 py-3">
              <div>
                <p className="flex flex-wrap items-center gap-2 font-semibold">
                  {STATEMENT_LABELS[d.type as StatementKind] ?? d.type}
                  <RefBadge>{d.serial}</RefBadge>
                  {d.status === "open" || d.status === "open_lots" ? <span className="rounded-full bg-amber-100 px-2 text-sm text-amber-950">Lot open</span> : null}
                </p>
                <p className="text-sm text-stone-700">
                  {[
                    d.subject.label,
                    d.subject.date ? formatDate(d.subject.date) : null,
                    LANGUAGE_OPTIONS.find((l) => l.value === d.language)?.label ?? d.language,
                    `version ${d.revision}`,
                    `issued ${formatDateTime(d.created_at)}`,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </p>
              </div>
              <DocumentActions doc={d} />
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function SendToFarmer({ doc }: { doc: DocumentMeta }) {
  const ws = useWorkspace();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [phone, setPhone] = useState("");
  const create = useMutation({
    mutationFn: () =>
      documentsApi.createDeliveryDraft(ws.workspaceId, doc.id, {
        destination_phone: phone.trim(),
        channel: "whatsapp",
        ...(LANGUAGE_OPTIONS.some((l) => l.value === doc.language) ? { language: doc.language as Language } : {}),
      }),
    onSuccess: async (draft) => {
      queryClient.setQueryData(queryKeys.draft(draft.id), draft);
      await navigate(ws.path(`drafts/${draft.id}`));
    },
  });
  const fieldError = isApiError(create.error, "validation_failed") ? (create.error.fields["destination_phone"] ?? create.error.message) : undefined;
  if (!open) {
    return (
      <Button variant="ghost" className="self-start" onClick={() => setOpen(true)} aria-expanded={false}>
        Send to farmer on WhatsApp
      </Button>
    );
  }
  return (
    <form
      noValidate
      className="flex flex-col gap-2 rounded-xl border border-stone-300 p-3"
      onSubmit={(e) => {
        e.preventDefault();
        create.mutate();
      }}
    >
      <TextField
        id={`deliver-phone-${doc.id}`}
        label="Farmer's WhatsApp number"
        hint="With country code, for example +919812345678. You will see a preview first; nothing is sent until you confirm."
        type="tel"
        inputMode="tel"
        autoComplete="off"
        value={phone}
        onChange={(e) => setPhone(e.target.value)}
        error={fieldError}
      />
      {create.isError && !fieldError ? <Alert tone="error">{create.error.message}</Alert> : null}
      <div className="flex flex-col gap-2 sm:flex-row">
        <Button type="submit" variant="secondary" loading={create.isPending} loadingText="Preparing…" data-testid="delivery-preview">
          Preview message
        </Button>
        <Button variant="ghost" onClick={() => setOpen(false)}>
          Not now
        </Button>
      </div>
    </form>
  );
}
