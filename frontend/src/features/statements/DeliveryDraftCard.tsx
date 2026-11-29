import { LANGUAGE_OPTIONS, STATEMENT_LABELS, type StatementKind } from "../../api/documents";
import { Alert, Card, KeyValues, RefBadge } from "../../components/ui";
import { str } from "../../lib/payload";
import type { ExtensionProps } from "../sales/SaleDraftCard";
import { obj } from "../sales/previewData";

export function DeliveryDraftCard({ draft }: ExtensionProps) {
  const p = draft.preview;
  const doc = obj(p["document"]) ?? {};
  const dest = obj(p["destination"]) ?? {};
  const elig = obj(p["eligibility"]) ?? {};
  const configured = elig["channel_configured"] === true;
  const reason = str(elig["blocked_reason"]);
  const language = str(p["language"]);
  return (
    <>
      {!configured ? (
        <div data-testid="delivery-not-configured">
          <Alert tone="warning" live={false} title="WhatsApp is not set up on this server">
            {reason === "not_configured" || !reason
              ? "Nothing can be sent from here, and nothing will be simulated. Download or print the PDF and share it yourself."
              : `This cannot be sent right now (${reason.replace(/_/g, " ")}).`}
          </Alert>
        </div>
      ) : null}
      <Card labelledBy="delivery-title">
        <h2 id="delivery-title" className="text-lg font-bold">
          Send statement on WhatsApp
        </h2>
        <KeyValues
          items={[
            {
              label: "Statement",
              value: (
                <span className="inline-flex flex-wrap items-center justify-end gap-2">
                  {STATEMENT_LABELS[str(doc["type"]) as StatementKind] ?? str(doc["type"]) ?? "—"}
                  {str(doc["serial"]) ? <RefBadge>{str(doc["serial"])}</RefBadge> : null}
                  {typeof doc["revision"] === "number" ? `version ${doc["revision"]}` : null}
                </span>
              ),
            },
            { label: "To", value: <span data-testid="delivery-destination">{str(dest["phone_masked"]) ?? "—"}</span> },
            { label: "Matches the phone saved for this farmer", value: dest["matches_party_phone"] === true ? "Yes" : "No" },
            { label: "Language", value: LANGUAGE_OPTIONS.find((l) => l.value === language)?.label ?? language ?? "—" },
            { label: "Can be sent", value: <span data-testid="delivery-eligible">{configured ? "Yes" : "No"}</span> },
          ]}
        />
        {str(p["message_text"]) ? (
          <div className="mt-3 rounded-xl bg-stone-100 p-3">
            <p className="text-sm font-semibold text-stone-700">Message text</p>
            <p className="whitespace-pre-line break-words">{str(p["message_text"])}</p>
          </div>
        ) : null}
        <p className="mt-2 text-sm text-stone-700">Confirming only queues one message. No money, stock or balances change.</p>
      </Card>
    </>
  );
}
