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
    mutationFn: (s: { sample_id: string; label: string; text: string }) => voiceApi.sendSample(ws.workspaceId, { client_request_id: randomId(), sample_id: s.sample_id }),
    onSuccess: (ack, s) => onSent(ack, s.text),
  });
  const items = samples.data?.items ?? [];
  if (!items.length) return null;
  return (
    <Card labelledBy="samples-title" className="border-2 border-amber-400 bg-gradient-to-b from-amber-50/70 to-white">
      <h2 id="samples-title" className="text-lg font-bold">
        Try a sample input
      </h2>
      <p className="text-sm font-semibold text-amber-950">Fictional sample input — sent as typed text through the same checks. This is not a real voice recording.</p>
      <ul className="mt-3 grid gap-2 lg:grid-cols-2">
        {items.map((s) => (
          <li key={s.sample_id} className="flex flex-col rounded-card border border-line bg-white p-3 shadow-card">
            <p className="font-semibold">
              <span className="mb-1.5 block w-fit rounded-full bg-amber-100 px-2 text-xs leading-6 font-bold text-amber-950">{s.label}</span>
              <span className="block break-words">“{s.text}”</span>
            </p>
            {s.description ? <p className="mt-1 text-sm text-stone-700">{s.description}</p> : null}
            <div className="mt-auto pt-3">
              <Button variant="secondary" onClick={() => send.mutate({ sample_id: s.sample_id, label: s.label, text: s.text })} disabled={send.isPending}>
                Send this sample input
              </Button>
            </div>
          </li>
        ))}
      </ul>
      {send.isError ? <Alert tone="error">{send.error.message}</Alert> : null}
    </Card>
  );
}
