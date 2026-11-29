import { useCallback, useEffect, useRef, useState } from "react";
import { classifyCaptureError, HARD_CAP_BYTES, HARD_CAP_MS, pickMimeType, type CaptureErrorKind } from "./mime";

export interface Recording {
  blob: Blob;
  mimeType: string;
  durationMs: number;
  /** True only when the hard safety cap (90 s / ~2 MB) stopped the recording. */
  hitHardCap: boolean;
}

export type RecorderState =
  | { status: "idle" }
  | { status: "requesting" }
  | { status: "recording"; startedAt: number }
  | { status: "done"; recording: Recording }
  | { status: "error"; kind: CaptureErrorKind };

function captureSupported(): boolean {
  return typeof window !== "undefined" && typeof window.MediaRecorder !== "undefined" && "getUserMedia" in (navigator.mediaDevices ?? {});
}

export function useRecorder() {
  const [state, setState] = useState<RecorderState>({ status: "idle" });
  const [elapsed, setElapsed] = useState(0);
  const streamRef = useRef<MediaStream | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const startedAtRef = useRef(0);
  const timerRef = useRef<number | null>(null);
  const discardRef = useRef(false);
  const cappedRef = useRef(false);
  const bytesRef = useRef(0);
  const stopAfterStartRef = useRef(false);
  const mountedRef = useRef(true);

  const releaseTracks = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
  }, []);

  const stop = useCallback(() => {
    const rec = recorderRef.current;
    if (rec && rec.state !== "inactive") rec.stop();
    else if (!rec) stopAfterStartRef.current = true;
  }, []);

  const cancel = useCallback(() => {
    discardRef.current = true;
    stopAfterStartRef.current = true;
    const rec = recorderRef.current;
    if (rec && rec.state !== "inactive") rec.stop();
    releaseTracks();
    recorderRef.current = null;
    chunksRef.current = [];
    setElapsed(0);
    setState({ status: "idle" });
  }, [releaseTracks]);

  const start = useCallback(async () => {
    if (recorderRef.current || streamRef.current) return;
    if (!captureSupported()) {
      setState({ status: "error", kind: window.isSecureContext === false ? "insecure" : "unsupported" });
      return;
    }
    discardRef.current = false;
    cappedRef.current = false;
    bytesRef.current = 0;
    stopAfterStartRef.current = false;
    chunksRef.current = [];
    setElapsed(0);
    setState({ status: "requesting" });
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    } catch (error) {
      if (mountedRef.current) setState({ status: "error", kind: classifyCaptureError(error) });
      return;
    }
    if (!mountedRef.current || discardRef.current) {
      stream.getTracks().forEach((t) => t.stop());
      return;
    }
    streamRef.current = stream;
    const mimeType = pickMimeType(MediaRecorder.isTypeSupported?.bind(MediaRecorder));
    let rec: MediaRecorder;
    try {
      rec = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
    } catch (error) {
      releaseTracks();
      setState({ status: "error", kind: classifyCaptureError(error) === "failed" ? "unsupported" : classifyCaptureError(error) });
      return;
    }
    recorderRef.current = rec;
    rec.ondataavailable = (e) => {
      if (e.data.size > 0) {
        chunksRef.current.push(e.data);
        bytesRef.current += e.data.size;
        if (bytesRef.current >= HARD_CAP_BYTES && rec.state === "recording") {
          cappedRef.current = true;
          rec.stop();
        }
      }
    };
    rec.onstop = () => {
      const durationMs = Date.now() - startedAtRef.current;
      const type = rec.mimeType || mimeType || "audio/webm";
      const blob = new Blob(chunksRef.current, { type });
      recorderRef.current = null;
      releaseTracks();
      if (!mountedRef.current || discardRef.current) return;
      if (blob.size === 0) {
        setState({ status: "error", kind: "interrupted" });
        return;
      }
      setElapsed(durationMs);
      setState({ status: "done", recording: { blob, mimeType: type, durationMs, hitHardCap: cappedRef.current } });
    };
    rec.onerror = () => {
      discardRef.current = true;
      releaseTracks();
      recorderRef.current = null;
      if (mountedRef.current) setState({ status: "error", kind: "interrupted" });
    };
    stream.getTracks().forEach((track) => {
      track.addEventListener("ended", () => {
        if (recorderRef.current === rec && rec.state !== "inactive") {
          discardRef.current = true;
          rec.stop();
          if (mountedRef.current) setState({ status: "error", kind: "interrupted" });
        }
      });
    });
    startedAtRef.current = Date.now();
    rec.start(250);
    setState({ status: "recording", startedAt: startedAtRef.current });
    timerRef.current = window.setInterval(() => {
      const ms = Date.now() - startedAtRef.current;
      setElapsed(ms);
      if (ms >= HARD_CAP_MS && rec.state === "recording") {
        cappedRef.current = true;
        rec.stop();
      }
    }, 200);
    if (stopAfterStartRef.current) rec.stop();
  }, [releaseTracks]);

  const reset = useCallback(() => {
    setElapsed(0);
    setState({ status: "idle" });
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      discardRef.current = true;
      const rec = recorderRef.current;
      if (rec && rec.state !== "inactive") rec.stop();
      recorderRef.current = null;
      streamRef.current?.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
      if (timerRef.current !== null) window.clearInterval(timerRef.current);
    };
  }, []);

  return { state, elapsed, start, stop, cancel, reset, supported: captureSupported() };
}
