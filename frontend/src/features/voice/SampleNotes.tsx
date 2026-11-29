import { useMutation, useQuery } from "@tanstack/react-query";
import { voiceApi, type IntakeAck } from "../../api/voice";
import { Alert, Button, Card } from "../../components/ui";
import { randomId } from "../../lib/idempotency";
import { useWorkspace } from "../../state/workspace";

/** Sample workspaces only: send a fictional, labelled note through the same pipeline. Not real transcription. */
export function SampleNotes({ onSent }: { onSent: (ack: IntakeAck, label: string) => void }) {
  const ws = useWorkspace();
  const samples = useQuery({ queryKey: ["workspace", ws.workspaceId, "voice-samples"], queryFn: () => voiceApi.samples(ws.workspaceId), retry: false, staleTime: 300_000 });
  const send = useMutation({
    mutationFn: (s: { sample_id: string; label: string }) => voiceApi.sendSample(ws.workspaceId, { client_request_id: randomId(), sample_id: s.sample_id }),
    onSuccess: (ack, s) => onSent(ack, `Sample: ${s.label}`),
  });
  const items = samples.data?.items ?? [];
  if (!items.length) return null;
  return (
    <Card labelledBy="samples-title" className="border-2 border-amber-500">
      <h2 id="samples-title" className="text-lg font-bold">
        Try a sample input
      </h2>
      <p className="text-sm font-semibold text-amber-950">Fictional sample input — sent as typed text through the same checks. This is not a real voice recording.</p>
      <ul className="mt-2 flex flex-col gap-2">
        {items.map((s) => (
          <li key={s.sample_id} className="rounded-xl border border-stone-300 p-3">
            <p className="font-semibold">
              <span className="mr-2 rounded bg-amber-100 px-1.5 text-sm text-amber-950">{s.label}</span>“{s.text}”
            </p>
            {s.description ? <p className="text-sm text-stone-700">{s.description}</p> : null}
            <Button variant="secondary" className="mt-2" onClick={() => send.mutate({ sample_id: s.sample_id, label: s.label })} disabled={send.isPending}>
              Send this sample input
            </Button>
          </li>
        ))}
      </ul>
      {send.isError ? <Alert tone="error">{send.error.message}</Alert> : null}
    </Card>
  );
}
