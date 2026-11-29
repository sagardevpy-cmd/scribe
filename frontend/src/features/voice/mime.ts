export const MIME_CANDIDATES = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4", "audio/webm", "audio/ogg"] as const;

/** Notes longer than this are kept by the server but not processed (D16); the client never trims them. */
export const PROCESSABLE_MS = 30_000;
/** Hard safety cap so a forgotten recording cannot grow without bound; matches the server's 2 MB upload limit. */
export const HARD_CAP_MS = 90_000;
export const HARD_CAP_BYTES = 2 * 1024 * 1024 - 16 * 1024;

export type DurationClass = "ok" | "too_long";

export function classifyDuration(ms: number): DurationClass {
  return ms > PROCESSABLE_MS ? "too_long" : "ok";
}

export function pickMimeType(isTypeSupported: ((type: string) => boolean) | undefined): string | null {
  if (!isTypeSupported) return null;
  for (const type of MIME_CANDIDATES) {
    try {
      if (isTypeSupported(type)) return type;
    } catch {
      // Some browsers throw for unknown types; treat as unsupported.
    }
  }
  return null;
}

export type CaptureErrorKind = "denied" | "no_device" | "busy" | "unsupported" | "insecure" | "interrupted" | "failed";

export function classifyCaptureError(error: unknown): CaptureErrorKind {
  const name = error && typeof error === "object" && "name" in error ? String(error.name) : "";
  switch (name) {
    case "NotAllowedError":
    case "PermissionDeniedError":
      return "denied";
    case "SecurityError":
      return "insecure";
    case "NotFoundError":
    case "DevicesNotFoundError":
    case "OverconstrainedError":
      return "no_device";
    case "NotReadableError":
    case "TrackStartError":
    case "AbortError":
      return "busy";
    case "NotSupportedError":
    case "TypeError":
      return "unsupported";
    default:
      return "failed";
  }
}

export const CAPTURE_ERROR_MESSAGES: Record<CaptureErrorKind, { title: string; body: string }> = {
  denied: {
    title: "Microphone permission is blocked",
    body: "Allow the microphone for this site in your browser settings, or type the sale in the box below.",
  },
  insecure: {
    title: "Microphone is not available on this connection",
    body: "The browser only allows the microphone on a secure (https) page. Type the sale in the box below.",
  },
  no_device: { title: "No microphone found", body: "Connect a microphone, or type the sale in the box below." },
  busy: {
    title: "The microphone is being used by another app",
    body: "Close the other app (for example a call) and try again, or type the sale below.",
  },
  unsupported: {
    title: "This browser cannot record audio",
    body: "Use a recent Chrome, Edge, Firefox or Safari, or type the sale in the box below.",
  },
  interrupted: {
    title: "Recording was interrupted",
    body: "The microphone stopped (for example a call came in). Nothing was sent. Record again or type the sale below.",
  },
  failed: { title: "Could not start recording", body: "Try again, or type the sale in the box below." },
};

export function formatElapsed(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${s.toString().padStart(2, "0")}`;
}
