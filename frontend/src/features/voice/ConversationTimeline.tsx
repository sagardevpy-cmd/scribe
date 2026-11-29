import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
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
  const ws = useWorkspace();
  const b = ev.body ?? {};
  const time = <span className="text-xs text-stone-600">{formatDateTime(ev.created_at)}</span>;
  switch (ev.kind) {
    case "user_text": {
      const sample = b["sample"] === true || b["channel"] === "sample";
      return (
        <div className="ml-8 rounded-xl bg-brand-50 p-3">
          <p className="text-sm font-semibold text-brand-900">
            {sample ? (
              <span className="mr-2 rounded bg-amber-100 px-1.5 text-amber-950" data-testid="sample-input-label">
                Fictional sample input
              </span>
            ) : null}
            You typed{str(b["channel"]) === "whatsapp" ? " on WhatsApp" : ""} {time}
          </p>
          <p className="break-words">{str(b["text"]) ?? ""}</p>
        </div>
      );
    }
    case "user_audio":
      return (
        <div className="ml-8 rounded-xl bg-brand-50 p-3">
          <p className="text-sm font-semibold text-brand-900">
            You sent a voice note{str(b["channel"]) === "whatsapp" ? " on WhatsApp" : ""} {time}
          </p>
        </div>
      );
    case "transcript":
      return (
        <div className="ml-8 rounded-xl bg-stone-100 p-3">
          <p className="text-sm font-semibold text-stone-700">We heard {time}</p>
          <p className="break-words">“{str(b["text"]) ?? ""}”</p>
        </div>
      );
    case "assistant":
      return (
        <div className="mr-8 rounded-xl border border-stone-300 bg-white p-3">
          <p className="text-sm font-semibold text-stone-700">TradeScribe {time}</p>
          <p className="break-words">{str(b["text"]) ?? ""}</p>
        </div>
      );
    case "clarification":
      return (
        <div className="mr-8 rounded-xl border-2 border-amber-500 bg-amber-50 p-3">
          <p className="text-sm font-semibold text-amber-950">Question {time}</p>
          <p className="break-words">{str(b["question"]) ?? ""}</p>
        </div>
      );
    case "draft": {
      const id = str(b["draft_id"]);
      const committed = str(b["status"]) === "committed";
      return (
        <div className="mr-8 rounded-xl border-2 border-amber-500 bg-white p-3">
          <p className="text-sm font-semibold">
            {b["resumed"] === true ? "Sale drafted after the new buyer was confirmed · " : ""}
            {committed ? "Saved draft" : "Draft · not saved until you confirm"} {time}
          </p>
          <p className="break-words">{str(b["summary"]) ?? str(b["kind"]) ?? "Draft"}</p>
          {id ? (
            <Link to={ws.path(`drafts/${id}`)} className="inline-flex min-h-11 items-center font-semibold text-brand-900 underline underline-offset-4">
              Open draft
            </Link>
          ) : null}
        </div>
      );
    }
    case "error":
      return (
        <div className="mr-8 rounded-xl border-l-4 border-red-700 bg-red-50 p-3">
          <p className="text-sm font-semibold text-red-900">Problem {time}</p>
          <p className="break-words">{str(b["message"]) ?? "Something went wrong. Nothing was saved."}</p>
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
        Conversation
      </h2>
      <p className="text-sm text-stone-700">Everything you sent{whatsappEnabled ? " here and on WhatsApp" : ""}, newest at the bottom.</p>
      {conv.isError ? <Alert tone="error">{conv.error.message}</Alert> : null}
      {events.isError ? <Alert tone="error">{events.error.message}</Alert> : null}
      {!conversationId && !conv.isPending ? <p className="mt-2 text-stone-700">Nothing yet. Record, type or try a sample above.</p> : null}
      {items.length ? (
        <ol className="mt-3 flex flex-col gap-2" data-testid="conversation-timeline" aria-label="Conversation history">
          {items.map((ev) => (
            <li key={ev.id}>
              <EventRow ev={ev} />
            </li>
          ))}
        </ol>
      ) : null}
    </Card>
  );
}
