import { useState } from "react";
import { fetchBlob, pdfPath, saveBlob } from "../../api/documents";
import { Alert, Button } from "../../components/ui";
import { useWorkspace } from "../../state/workspace";

/** Download or print a statement PDF with the signed-in session (no public links). */
export function DocumentDownload({ documentId, language, serial }: { documentId: string; language?: string | undefined; serial?: string | undefined }) {
  const ws = useWorkspace();
  const [busy, setBusy] = useState<"download" | "print" | null>(null);
  const [error, setError] = useState<string | null>(null);
  async function run(action: "download" | "print") {
    setBusy(action);
    setError(null);
    try {
      const { blob, filename } = await fetchBlob(pdfPath(documentId, language), ws.workspaceId);
      if (action === "download") saveBlob(blob, filename ?? `${serial ?? "statement"}.pdf`);
      else {
        const url = URL.createObjectURL(blob);
        const win = window.open(url, "_blank", "noopener");
        if (!win) saveBlob(blob, filename ?? `${serial ?? "statement"}.pdf`);
        window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not get the PDF.");
    } finally {
      setBusy(null);
    }
  }
  return (
    <div className="mt-2 flex flex-col gap-2">
      <div className="flex flex-col gap-2 sm:flex-row">
        <Button variant="secondary" onClick={() => void run("download")} loading={busy === "download"} loadingText="Downloading…">
          Download PDF
        </Button>
        <Button variant="secondary" onClick={() => void run("print")} loading={busy === "print"} loadingText="Opening…">
          Print
        </Button>
      </div>
      {error ? <Alert tone="error">{error}</Alert> : null}
    </div>
  );
}
