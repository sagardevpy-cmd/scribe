import { describe, expect, it } from "vitest";
import { classifyCaptureError, classifyDuration, formatElapsed, HARD_CAP_MS, pickMimeType, PROCESSABLE_MS } from "./mime";

describe("pickMimeType", () => {
  it("prefers webm/opus when supported", () => {
    expect(pickMimeType(() => true)).toBe("audio/webm;codecs=opus");
  });
  it("falls back to ogg/opus then mp4", () => {
    expect(pickMimeType((t) => t === "audio/ogg;codecs=opus" || t === "audio/mp4")).toBe("audio/ogg;codecs=opus");
    expect(pickMimeType((t) => t === "audio/mp4")).toBe("audio/mp4");
  });
  it("returns null when nothing or no checker is available", () => {
    expect(pickMimeType(() => false)).toBeNull();
    expect(pickMimeType(undefined)).toBeNull();
  });
  it("treats a throwing checker as unsupported", () => {
    expect(
      pickMimeType(() => {
        throw new Error("boom");
      }),
    ).toBeNull();
  });
});

describe("classifyCaptureError", () => {
  it("maps DOMException names", () => {
    expect(classifyCaptureError({ name: "NotAllowedError" })).toBe("denied");
    expect(classifyCaptureError({ name: "NotFoundError" })).toBe("no_device");
    expect(classifyCaptureError({ name: "NotReadableError" })).toBe("busy");
    expect(classifyCaptureError({ name: "SecurityError" })).toBe("insecure");
    expect(classifyCaptureError(new Error("x"))).toBe("failed");
  });
});

describe("formatElapsed", () => {
  it("formats m:ss", () => {
    expect(formatElapsed(0)).toBe("0:00");
    expect(formatElapsed(9_999)).toBe("0:09");
    expect(formatElapsed(30_000)).toBe("0:30");
  });
});

describe("classifyDuration", () => {
  it("treats up to 30 s as processable and anything longer as too long (never trimmed)", () => {
    expect(classifyDuration(0)).toBe("ok");
    expect(classifyDuration(PROCESSABLE_MS)).toBe("ok");
    expect(classifyDuration(PROCESSABLE_MS + 1)).toBe("too_long");
    expect(classifyDuration(45_000)).toBe("too_long");
  });
  it("keeps recording well past the 30 s processing limit before the hard safety cap", () => {
    expect(HARD_CAP_MS).toBeGreaterThan(PROCESSABLE_MS * 2);
  });
});
