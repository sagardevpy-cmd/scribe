import { useParams } from "react-router";
import { Card, PageTitle, RefBadge } from "../../components/ui";
import { useWorkspace } from "../../state/workspace";
import { SpeakButton } from "../voice/SpeakButton";

const KIND_LABELS: Record<string, string> = { sale: "sale", payment: "payment", arrival: "delivery", lot_intake: "lot", opening_balance: "earlier balance" };

/** D40: corrections are spoken; the impact preview appears on the correction draft card in the assistant. */
export function AmendmentPage() {
  const { targetKind = "", targetId = "" } = useParams();
  const ws = useWorkspace();
  const kind = KIND_LABELS[targetKind] ?? "record";
  return (
    <>
      <PageTitle sub="Saved records are never edited in place. A correction is a new, labelled entry; the original stays in the history.">
        Correct a {kind}
      </PageTitle>
      <Card labelledBy="amend-voice-title">
        <h2 id="amend-voice-title" className="text-lg font-bold">
          Say the correction
        </h2>
        <p className="mt-1 flex flex-wrap items-center gap-2 text-stone-700">
          Record <RefBadge>{targetId.slice(0, 8)}</RefBadge>
        </p>
        {ws.can("amend_finalised") ? (
          <>
            <p className="mt-2 text-stone-700">
              Tell the assistant what was wrong and what is right. It prepares a correction card showing the effect on stock, dues and payables; nothing
              changes until you press Confirm on that card.
            </p>
            <SpeakButton hint="correction" className="mt-3" />
          </>
        ) : (
          <p className="mt-2 text-stone-700">Only the owner or a trusted munim can correct saved records. Ask them to say the correction.</p>
        )}
      </Card>
    </>
  );
}
