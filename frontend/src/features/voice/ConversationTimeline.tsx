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
  const time = <span className="text-xs font-normal text-stone-600">{formatDateTime(ev.created_at)}</span>;
  switch (ev.kind) {
    case "user_text": {
      const sample = b["sample"] === true || b["channel"] === "sample";
      return (
        <div className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-md bg-brand-700 p-3 text-white shadow-card">
          <p className="text-sm font-semibold text-white/90">
            {sample ? (
              <span className="mr-2 rounded-full bg-amber-100 px-2 text-xs leading-5 font-bold text-amber-950" data-testid="sample-input-label">
                Fictional sample input
              </span>
            ) : null}
            You typed{str(b["channel"]) === "whatsapp" ? " on WhatsApp" : ""} <span className="text-white/80 [&>span]:text-white/80">{time}</span>
          </p>
          <p className="break-words">{str(b["text"]) ?? ""}</p>
        </div>
      );
    }
    case "user_audio":
      return (
        <div className="ml-auto flex w-fit max-w-[85%] items-center gap-2 rounded-2xl rounded-br-md bg-brand-700 p-3 text-white shadow-card">
          <svg viewBox="0 0 24 24" className="size-5 shrink-0" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
            <path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3" />
          </svg>
          <p className="text-sm font-semibold">
            You sent a voice note{str(b["channel"]) === "whatsapp" ? " on WhatsApp" : ""} <span className="[&>span]:text-white/80">{time}</span>
          </p>
        </div>
      );
    case "transcript":
      return (
        <div className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-md bg-brand-50 p-3 ring-1 ring-brand-100">
          <p className="text-sm font-semibold text-brand-900">We heard {time}</p>
          <p className="break-words">“{str(b["text"]) ?? ""}”</p>
        </div>
      );
    case "assistant":
      return (
        <div className="w-fit max-w-[85%] rounded-2xl rounded-bl-md border border-line bg-white p-3 shadow-card">
          <p className="text-sm font-semibold text-brand-800">TradeScribe {time}</p>
          <p className="break-words">{str(b["text"]) ?? ""}</p>
        </div>
      );
    case "clarification":
      return (
        <div className="w-fit max-w-[85%] rounded-2xl rounded-bl-md border-2 border-amber-400 bg-amber-50 p-3">
          <p className="text-sm font-semibold text-amber-950">Question {time}</p>
          <p className="break-words">{str(b["question"]) ?? ""}</p>
        </div>
      );
    case "draft": {
      const id = str(b["draft_id"]);
      const committed = str(b["status"]) === "committed";
      return (
        <div className={`w-fit max-w-[85%] rounded-2xl rounded-bl-md border-2 bg-white p-3 shadow-card ${committed ? "border-brand-600" : "border-amber-400"}`}>
          <p className="text-sm font-semibold">
            {b["resumed"] === true ? "Sale drafted after the new buyer was confirmed · " : ""}
            {committed ? "Recorded" : "Waiting for your answer"} {time}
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
        <div className="w-fit max-w-[85%] rounded-2xl rounded-bl-md border-l-4 border-red-700 bg-red-50 p-3">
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
        <ol className="mt-3 flex flex-col gap-2.5 rounded-card bg-surface-sunken/60 p-2 sm:p-3" data-testid="conversation-timeline" aria-label="Conversation history">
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
