import { useParams } from "react-router";
import { PartyIdentity } from "../../components/draft/PreviewParts";
import { Alert, Card, Loading, PageTitle } from "../../components/ui";
import { useParty } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";
import { SpeakButton } from "../voice/SpeakButton";

/** D40: merging duplicates is spoken; the owner reviews the impact preview on the merge draft card and confirms there. */
export function MergePage() {
  const { partyId = "" } = useParams();
  const ws = useWorkspace();
  const party = useParty(ws.workspaceId, partyId);
  return (
    <>
      <PageTitle sub="Merging keeps every original record and reference; nothing is deleted.">Merge duplicate people</PageTitle>
      {party.isPending ? <Loading /> : party.isError ? <Alert tone="error">{party.error.message}</Alert> : (
        <Card labelledBy="merge-party-title">
          <h2 id="merge-party-title" className="text-lg font-bold">
            This person
          </h2>
          <PartyIdentity party={party.data} />
        </Card>
      )}
      <Card className="mt-4" labelledBy="merge-voice-title">
        <h2 id="merge-voice-title" className="text-lg font-bold">
          {ws.can("merge_parties") ? "Say which records are the same person" : "Only the owner can merge people"}
        </h2>
        {ws.can("merge_parties") ? (
          <>
            <p className="mt-1 text-stone-700">
              Name both references. The assistant shows a merge card with its impact (balances and open drafts affected); nothing changes until you
              press Confirm on that card.
            </p>
            <SpeakButton hint="merge" className="mt-3" />
          </>
        ) : (
          <p className="mt-1 text-stone-700">Ask the owner if two records are the same person.</p>
        )}
      </Card>
    </>
  );
}
