import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState, type FormEvent, type KeyboardEvent, type PointerEvent } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { ApiError } from "../../api/client";
import { api, queryKeys } from "../../api/endpoints";
import { uploadAudio, voiceApi, type IntakeAck } from "../../api/voice";
import { Alert, Button, Card, PageTitle, TextArea } from "../../components/ui";
import { randomId } from "../../lib/idempotency";
import { getItem, setItem } from "../../lib/storage";
import { useWorkspace } from "../../state/workspace";
import { enqueueRecording, QueueUnavailableError } from "../offline/queue";
import { JobCard } from "./JobTimeline";
import { SampleNotes } from "./SampleNotes";
import { isHintKey } from "./hints";
import { VoiceExamples } from "./VoiceExamples";
import { ConversationTimeline } from "./ConversationTimeline";
import { CAPTURE_ERROR_MESSAGES, classifyDuration, formatElapsed, HARD_CAP_MS, PROCESSABLE_MS } from "./mime";
import { useRecorder, type Recording } from "./useRecorder";
import "./voice.css";

export const GOLDEN_SENTENCE = "Ramesh ka tamatar, barah crate, teen sau chalees, Salim bhai, udhaar";

interface Turn {
  id: string;
  kind: "audio" | "text";
  text?: string;
  ack: IntakeAck;
}

function retryableUpload(error: unknown): boolean {
  return error instanceof ApiError && (error.code === "network_error" || error.status === 401 || error.status >= 500);
}

function conversationKey(ws: string) {
  return `conversation:${ws}`;
}

function intakeErrorMessage(error: unknown): { title: string; body: string } {
  if (error instanceof ApiError) {
    if (error.code === "audio_too_large" || error.code === "audio_too_long")
      return { title: "The note is longer than 30 seconds", body: "It was kept but not processed. Please record a shorter note." };
    if (error.code === "unsupported_audio" || error.code === "media_unreadable")
      return { title: "This audio format is not supported", body: "Record again in this browser, or type the sale below." };
    if (error.code === "network_error")
      return { title: "Not sent yet", body: "Could not reach TradeScribe. Your recording is still here; press Send again. It will not be sent twice." };
    if (error.code === "idempotency_conflict")
      return { title: "Already sent with different content", body: "Discard this recording and record again." };
    return { title: "Not sent", body: error.message };
  }
  return { title: "Not sent", body: "Something went wrong. Try again." };
}

export function AssistantPage() {
  const ws = useWorkspace();
  const [params] = useSearchParams();
  const hintParam = params.get("hint");
  const hint = isHintKey(hintParam) ? hintParam : null;
  const config = useQuery({ queryKey: queryKeys.config, queryFn: api.config, staleTime: 60_000 });
  const recorder = useRecorder();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [conversationId, setConversationId] = useState<string | null>(() => getItem("session", conversationKey(ws.workspaceId)));
  const requestIds = useRef(new WeakMap<Blob, string>());
  const [holding, setHolding] = useState(false);
  const [text, setText] = useState("");
  const [textError, setTextError] = useState<string | undefined>();
  const textRequestId = useRef<string | null>(null);
  const timelineRef = useRef<HTMLDivElement>(null);

  const recording = recorder.state.status === "done" ? recorder.state.recording : null;
  const audioUrl = useMemo(() => (recording ? URL.createObjectURL(recording.blob) : null), [recording]);
  useEffect(() => () => {
    if (audioUrl) URL.revokeObjectURL(audioUrl);
  }, [audioUrl]);

  const requestIdFor = (rec: Recording) => {
    let id = requestIds.current.get(rec.blob);
    if (!id) {
      id = randomId();
      requestIds.current.set(rec.blob, id);
    }
    return id;
  };

  const addTurn = (turn: Turn) => setTurns((t) => (t.some((x) => x.ack.job_id === turn.ack.job_id) ? t : [turn, ...t]));

  const remember = (ack: IntakeAck) => {
    if (ack.conversation_id && ack.conversation_id !== conversationId) {
      setConversationId(ack.conversation_id);
      setItem("session", conversationKey(ws.workspaceId), ack.conversation_id);
    }
  };

  const navigate = useNavigate();
  const [keeping, setKeeping] = useState(false);
  const [keepError, setKeepError] = useState<string | null>(null);
  const keepOnDevice = async (rec: Recording) => {
    setKeeping(true);
    setKeepError(null);
    try {
      await enqueueRecording(rec.blob, {
        userId: ws.me.user.id,
        workspaceId: ws.workspaceId,
        clientRequestId: requestIdFor(rec),
        mimeType: rec.mimeType,
        durationMs: rec.durationMs,
      });
      upload.reset();
      recorder.reset();
      await navigate(ws.path("offline"));
    } catch (e) {
      setKeepError(e instanceof QueueUnavailableError ? e.message : "Could not store the recording on this device. Keep this page open and press Send again.");
    } finally {
      setKeeping(false);
    }
  };

  const upload = useMutation({
    mutationFn: ({ rec, requestId }: { rec: Recording; requestId: string }) =>
      uploadAudio(ws.workspaceId, rec.blob, requestId),
    onSuccess: (ack, vars) => {
      remember(ack);
      setTurns((t) => (t.some((x) => x.ack.job_id === ack.job_id) ? t : [{ id: vars.requestId, kind: "audio", ack }, ...t]));
      recorder.reset();
      upload.reset();
      window.setTimeout(() => timelineRef.current?.focus(), 0);
    },
  });

  const sendText = useMutation({
    mutationFn: (args: { text: string; requestId: string; draftId?: string | null }) =>
      voiceApi.sendText(ws.workspaceId, {
        text: args.text,
        client_request_id: args.requestId,
        ...(args.draftId ? { reply_to_draft_id: args.draftId } : {}),
      }),
    onSuccess: (ack, vars) => {
      remember(ack);
      setTurns((t) => (t.some((x) => x.ack.job_id === ack.job_id) ? t : [{ id: vars.requestId, kind: "text", text: vars.text, ack }, ...t]));
      if (vars.requestId === textRequestId.current) {
        textRequestId.current = null;
        setText("");
      }
      window.setTimeout(() => timelineRef.current?.focus(), 0);
    },
  });

  const submitText = (e: FormEvent) => {
    e.preventDefault();
    const value = text.trim();
    if (!value) {
      setTextError("Type what was sold, for example: " + GOLDEN_SENTENCE);
      return;
    }
    setTextError(undefined);
    textRequestId.current ??= randomId();
    sendText.mutate({ text: value, requestId: textRequestId.current });
  };

  const st = recorder.state;
  const isRecording = st.status === "recording";
  const isRequesting = st.status === "requesting";
  const remaining = Math.max(0, PROCESSABLE_MS - recorder.elapsed);
  const overWhileRecording = isRecording && recorder.elapsed > PROCESSABLE_MS;
  const tooLong = recording ? classifyDuration(recording.durationMs) === "too_long" : false;

  const onHoldStart = (e: PointerEvent<HTMLButtonElement>) => {
    if (e.button !== 0 || isRecording || recording) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    setHolding(true);
    void recorder.start();
  };
  const onHoldEnd = () => {
    if (!holding) return;
    setHolding(false);
    recorder.stop();
  };
  const onHoldKey = (e: KeyboardEvent<HTMLButtonElement>, down: boolean) => {
    if (e.key !== " " && e.key !== "Enter") return;
    e.preventDefault();
    if (down && !e.repeat && !holding && !isRecording && !recording) {
      setHolding(true);
      void recorder.start();
    } else if (!down) onHoldEnd();
  };

  const providers = config.data?.providers;
  const notConfigured = providers && (!providers.model.configured || !providers.speech.configured);

  return (
    <div className="flex flex-col gap-4">
      <PageTitle sub="Say what happened — arrivals, sales, money, settlements, pattis, questions or closing the day. Complete entries are recorded automatically and shown as a table; if something is missing, the assistant asks.">Speak</PageTitle>

      {notConfigured ? (
        <Alert tone="warning" title="Voice notes can't be understood right now" live={false}>
          Notes you send are kept, but may not turn into drafts yet. Please try again a little later.
        </Alert>
      ) : null}

      <section
        aria-labelledby="record-title"
        className="relative isolate overflow-hidden rounded-card bg-brand-hero p-4 text-white shadow-raised sm:p-6"
        data-recording={isRecording || undefined}
      >
        <div className="bg-mandi-pattern pointer-events-none absolute inset-0 -z-10 opacity-70" aria-hidden="true" />
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div className="min-w-0">
            <h2 id="record-title" className="text-lg font-bold sm:text-xl">
              Record a voice note
            </h2>
            <p className="text-sm text-white/85">Up to 30 seconds. Example: “{GOLDEN_SENTENCE}”.</p>
          </div>
          <span
            aria-hidden="true"
            className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-bold tracking-wide uppercase ring-1 transition-colors ${
              isRecording ? "bg-red-600 text-white ring-white/30" : recording ? "bg-haldi-400 text-stone-900 ring-black/5" : "bg-white/10 text-white ring-white/25"
            }`}
          >
            <span className={`size-2 rounded-full ${isRecording ? "ts-blink bg-white" : recording ? "bg-stone-900" : "bg-emerald-300"}`} />
            {isRecording ? "Listening" : isRequesting ? "Starting" : recording ? "Ready to send" : "Ready"}
          </span>
        </div>

        {st.status === "error" ? (
          <div className="mt-3">
            <Alert tone="error" title={CAPTURE_ERROR_MESSAGES[st.kind].title}>
              {CAPTURE_ERROR_MESSAGES[st.kind].body}
            </Alert>
          </div>
        ) : null}

        {!recording ? (
          <div className="mt-5 flex flex-col items-center gap-3">
            <div className="relative flex size-44 items-center justify-center">
              {isRecording ? (
                <>
                  <span className="animate-mic-pulse absolute inset-4 rounded-full bg-red-400/50" aria-hidden="true" />
                  <span className="animate-mic-pulse absolute inset-4 rounded-full bg-red-300/40" style={{ animationDelay: "0.55s" }} aria-hidden="true" />
                  <span className="animate-mic-pulse absolute inset-4 rounded-full bg-white/25" style={{ animationDelay: "1.1s" }} aria-hidden="true" />
                </>
              ) : (
                <>
                  <span className="ts-breathe absolute inset-0 rounded-full bg-white/10" aria-hidden="true" />
                  <span className="absolute inset-2 rounded-full ring-1 ring-white/20" aria-hidden="true" />
                </>
              )}
              <button
                type="button"
                onClick={() => (isRecording ? recorder.stop() : void recorder.start())}
                disabled={isRequesting || !recorder.supported}
                aria-pressed={isRecording}
                className={`press relative flex size-36 flex-col items-center justify-center gap-1 rounded-full text-base font-bold shadow-float transition-colors duration-200 focus-visible:outline-4 focus-visible:outline-offset-4 focus-visible:outline-haldi-400 disabled:bg-stone-300 disabled:text-stone-700 ${
                  isRecording ? "bg-red-700 text-white hover:bg-red-800" : "bg-white text-brand-800 hover:bg-brand-50"
                }`}
                data-testid="record-toggle"
              >
                <span
                  className={`flex size-14 items-center justify-center rounded-full ${isRecording ? "bg-white/15" : "bg-gradient-to-br from-brand-600 to-brand-800 text-white shadow-brand"}`}
                  aria-hidden="true"
                >
                  <svg viewBox="0 0 24 24" className="size-8" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
                    {isRecording ? <rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor" /> : <path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3" />}
                  </svg>
                </span>
                {isRecording ? "Tap to stop" : isRequesting ? "Starting…" : "Tap to record"}
              </button>
            </div>
            <div className={`ts-wave ${isRecording ? "text-white" : "text-white/40"}`} data-live={isRecording} aria-hidden="true">
              {Array.from({ length: 21 }, (_, i) => (
                <span key={i} style={{ animationDelay: `${(i * 97) % 700}ms` }} />
              ))}
            </div>
            <p className="tabular text-3xl font-bold tracking-tight" data-testid="record-elapsed">
              {formatElapsed(recorder.elapsed)}{" "}
              <span className="text-base font-medium text-white/80">
                <span aria-hidden="true">/ 0:30</span>
                <span className="sr-only">of 30 seconds</span>
              </span>
            </p>
            <div className="h-1.5 w-full max-w-xs overflow-hidden rounded-full bg-white/15" aria-hidden="true">
              <div
                className={`h-full rounded-full transition-[width] duration-200 ease-linear ${overWhileRecording ? "bg-amber-300" : "bg-gradient-to-r from-haldi-400 to-saffron"}`}
                style={{ width: `${Math.min(100, (recorder.elapsed / PROCESSABLE_MS) * 100)}%` }}
              />
            </div>
            {isRecording && !overWhileRecording ? (
              <p className="text-sm font-medium text-white/90" role="status">
                Recording… {Math.ceil(remaining / 1000)} seconds left
              </p>
            ) : null}
            {overWhileRecording ? (
              <p className="rounded-lg bg-amber-100 px-3 py-2 text-sm font-semibold text-amber-950" role="status" data-testid="over-limit-live">
                Over 30 seconds — this note will be kept but not processed. Stop and record a shorter one.
              </p>
            ) : null}
            <button
              type="button"
              onPointerDown={onHoldStart}
              onPointerUp={onHoldEnd}
              onPointerCancel={onHoldEnd}
              onKeyDown={(e) => onHoldKey(e, true)}
              onKeyUp={(e) => onHoldKey(e, false)}
              onContextMenu={(e) => e.preventDefault()}
              disabled={(isRequesting && !holding) || !recorder.supported || (isRecording && !holding)}
              className={`mt-1 min-h-12 w-full touch-none rounded-control border-2 px-4 font-semibold select-none transition-colors focus-visible:outline-4 focus-visible:outline-offset-2 focus-visible:outline-haldi-400 disabled:border-white/25 disabled:text-white/60 ${
                holding ? "border-white bg-white text-brand-900" : "border-white/70 bg-white/10 text-white hover:bg-white/20"
              }`}
              data-testid="hold-to-talk"
            >
              Hold to talk (release to stop)
            </button>
            {isRecording || isRequesting ? (
              <Button variant="danger" block onClick={recorder.cancel}>
                Cancel recording
              </Button>
            ) : null}
            {!recorder.supported ? <p className="text-sm text-white/90">Recording is not available in this browser. Type the sale below.</p> : null}
          </div>
        ) : (
          <div className="mt-4 flex flex-col gap-3 animate-fade-up" data-testid="recording-ready">
            {tooLong ? (
              <div data-testid="too-long-warning">
                <Alert tone="warning" title="This note is longer than 30 seconds">
                  It will be kept but not processed — please record a shorter note. Nothing in it is cut off.
                  {recording.hitHardCap ? ` Recording stopped at the ${HARD_CAP_MS / 1000}-second safety limit.` : ""}
                </Alert>
              </div>
            ) : null}
            <div className="flex items-center gap-3 rounded-card bg-white/10 p-3 ring-1 ring-white/20">
              <span className="animate-pop flex size-10 shrink-0 items-center justify-center rounded-full bg-haldi-400 text-stone-900" aria-hidden="true">
                <svg viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                  <path d="M5 12.5l4.5 4.5L19 7.5" />
                </svg>
              </span>
              <p className="font-semibold">Recorded {formatElapsed(recording.durationMs)} — not sent yet</p>
            </div>
            {audioUrl ? <audio controls src={audioUrl} className="w-full rounded-full" aria-label="Play back your recording" /> : null}
            {upload.isError ? (
              <Alert tone="error" title={intakeErrorMessage(upload.error).title}>
                {intakeErrorMessage(upload.error).body}
              </Alert>
            ) : null}
            {upload.isError && retryableUpload(upload.error) ? (
              <Button variant="secondary" block loading={keeping} loadingText="Keeping…" onClick={() => void keepOnDevice(recording)} data-testid="keep-offline">
                Keep on this device and send later
              </Button>
            ) : null}
            {keepError ? <Alert tone="error" title="The recording was NOT kept">{keepError}</Alert> : null}
            <Button
              block
              variant={tooLong ? "secondary" : "primary"}
              className={`min-h-14 text-lg ${tooLong ? "" : "bg-none! bg-white! text-brand-900! shadow-float hover:bg-brand-50!"}`}
              loading={upload.isPending}
              loadingText="Sending…"
              onClick={() => upload.mutate({ rec: recording, requestId: requestIdFor(recording) })}
              data-testid="send-recording"
            >
              {upload.isError ? "Send again" : tooLong ? "Send to keep it (will not be processed)" : "Send note"}
            </Button>
            <Button
              variant="secondary"
              block
              disabled={upload.isPending}
              onClick={() => {
                upload.reset();
                recorder.reset();
              }}
            >
              Discard and record again
            </Button>
          </div>
        )}
      </section>

      <VoiceExamples highlight={hint} />

      {ws.isSample ? <SampleNotes onSent={(ack, label) => addTurn({ id: ack.job_id, kind: "text", text: label, ack })} /> : null}

      <Card labelledBy="type-title">
        <h2 id="type-title" className="text-lg font-bold">
          Can&apos;t use the mic? Type instead
        </h2>
        <form onSubmit={submitText} noValidate className="mt-2 flex flex-col gap-3">
          <TextArea
            id="assistant-text"
            label="What happened?"
            hint="Any language or mix is fine, for example Hinglish."
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              textRequestId.current = null;
            }}
            error={textError}
            rows={3}
          />
          {sendText.isError ? (
            <Alert tone="error" title={intakeErrorMessage(sendText.error).title}>
              {intakeErrorMessage(sendText.error).body}
            </Alert>
          ) : null}
          <Button type="submit" loading={sendText.isPending} loadingText="Sending…">
            Send
          </Button>
        </form>
      </Card>

      <div ref={timelineRef} tabIndex={-1} role="region" aria-label="Your notes" className="flex flex-col gap-3 outline-none">
        {turns.length > 0 ? <h2 className="text-lg font-bold">Your notes</h2> : null}
        {turns.map((t) => (
          <JobCard
            key={t.ack.job_id}
            jobId={t.ack.job_id}
            hasAudio={t.kind === "audio"}
            label={t.kind === "audio" ? "Voice note" : `Typed: “${t.text ?? ""}”`}
            answering={sendText.isPending}
            onAnswer={({ text: answer, draftId }) => sendText.mutate({ text: answer, requestId: randomId(), draftId })}
          />
        ))}
      </div>
      <ConversationTimeline />
    </div>
  );
}
