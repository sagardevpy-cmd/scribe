import { useQuery } from "@tanstack/react-query";
import { voiceApi, type ConversationEvent } from "../../api/voice";
import { Alert, Card } from "../../components/ui";
import { formatDateTime } from "../../lib/format";
import { str } from "../../lib/payload";
import { useWhatsAppEnabled } from "../../state/session";
import { useWorkspace } from "../../state/workspace";

const SHOWN = 40;

async function allEvents(workspaceId: string, conversationId: string): Promise<ConversationEvent[]> {
  const out: ConversationEvent[] = [];
  let cursor: string | undefined;
  for (let page = 0; page < 20; page += 1) {
    const res = await voiceApi.events(workspaceId, conversationId, cursor);
    out.push(...res.items);
    if (res.items.length < 100 || res.next_cursor === cursor) break;
    cursor = res.next_cursor;
  }
  return out;
}

function EventRow({ ev }: { ev: ConversationEvent }) {
  const b = ev.body ?? {};
  const time = <span className="text-xs font-normal text-stone-600">{formatDateTime(ev.created_at)}</span>;
  switch (ev.kind) {
    case "user_text": {
      const sample = b["sample"] === true || b["channel"] === "sample";
      return (
        <div className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-md bg-brand-900 p-3 text-white shadow-card">
          <p className="text-sm font-semibold text-white/90">
            {sample ? (
              <span className="mr-2 rounded-full bg-amber-100 px-2 text-xs leading-5 font-bold text-amber-950" data-testid="sample-input-label">
                Fictional sample input
              </span>
            ) : null}
            आपने लिखा{str(b["channel"]) === "whatsapp" ? " (WhatsApp)" : ""} <span className="text-white/80 [&>span]:text-white/80">{time}</span>
          </p>
          <p className="break-words">{str(b["text"]) ?? ""}</p>
        </div>
      );
    }
    case "user_audio":
      return (
        <div className="ml-auto flex w-fit max-w-[85%] items-center gap-2 rounded-2xl rounded-br-md bg-brand-900 p-3 text-white shadow-card">
          <svg viewBox="0 0 24 24" className="size-5 shrink-0" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
            <path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3" />
          </svg>
          <p className="text-sm font-semibold">
            आपका वॉइस नोट{str(b["channel"]) === "whatsapp" ? " (WhatsApp)" : ""} <span className="[&>span]:text-white/80">{time}</span>
          </p>
        </div>
      );
    case "transcript":
      // Not shown: the user cares about the result, not the transcript.
      return null;
    case "clarification":
      return (
        <div className="w-fit max-w-[85%] rounded-2xl rounded-bl-md border-2 border-amber-400 bg-amber-50 p-3">
          <p className="text-sm font-semibold text-amber-950">सवाल {time}</p>
          <p className="break-words">{str(b["question"]) ?? ""}</p>
        </div>
      );
    case "draft":
      // Not shown: the assistant reply right after it already says what was recorded or what is needed.
      return null;
    case "error":
      return (
        <div className="w-fit max-w-[85%] rounded-2xl rounded-bl-md border-l-4 border-red-700 bg-red-50 p-3">
          <p className="text-sm font-semibold text-red-900">दिक्कत {time}</p>
          <p className="break-words">{str(b["message"]) ?? "कुछ गड़बड़ हुई। कुछ भी सेव नहीं हुआ।"}</p>
        </div>
      );
    default:
      return null;
  }
}

export function ConversationTimeline() {
  const whatsappEnabled = useWhatsAppEnabled();
  const ws = useWorkspace();
  const conv = useQuery({
    queryKey: ["workspace", ws.workspaceId, "conversation", "current"],
    queryFn: () => voiceApi.currentConversation(ws.workspaceId),
    refetchInterval: (q) => (q.state.data?.conversation_id ? false : 5000),
  });
  const conversationId = conv.data?.conversation_id ?? null;
  const events = useQuery({
    queryKey: ["workspace", ws.workspaceId, "conversation", conversationId, "events"],
    queryFn: () => allEvents(ws.workspaceId, conversationId!),
    enabled: Boolean(conversationId),
    refetchInterval: 4000,
  });
  const items = (events.data ?? []).slice(-SHOWN);

  return (
    <Card labelledBy="conversation-title">
      <h2 id="conversation-title" className="text-lg font-bold">
        बातचीत
      </h2>
      <p className="text-sm text-stone-700">आपने जो भी भेजा{whatsappEnabled ? " (यहाँ और WhatsApp पर)" : ""}, सबसे नया सबसे नीचे।</p>
      {conv.isError ? <Alert tone="error">{conv.error.message}</Alert> : null}
      {events.isError ? <Alert tone="error">{events.error.message}</Alert> : null}
      {!conversationId && !conv.isPending ? <p className="mt-2 text-stone-700">Nothing yet. Record, type or try a sample above.</p> : null}
      {items.length ? (
        <ol className="mt-3 flex flex-col gap-2.5 rounded-card bg-surface-sunken/60 p-2 sm:p-3" data-testid="conversation-timeline" aria-label="बातचीत">
          {items.map((ev) => (
            <li key={ev.id} className="flex flex-col animate-fade-in">
              <EventRow ev={ev} />
            </li>
          ))}
        </ol>
      ) : null}
    </Card>
  );
}
