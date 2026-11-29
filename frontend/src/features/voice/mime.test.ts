import { describe, expect, it } from "vitest";
import { classifyCaptureError, formatElapsed, pickMimeType } from "./mime";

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
