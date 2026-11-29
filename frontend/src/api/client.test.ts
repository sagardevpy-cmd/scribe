import { describe, expect, it } from "vitest";
import { ApiError, parseErrorBody, readCookie } from "./client";

describe("parseErrorBody", () => {
  it("parses the error envelope with field errors", () => {
    const err = parseErrorBody(422, {
      error: { code: "validation_failed", message: "Check the form.", details: { fields: { quantity: "Must be whole." } } },
    });
    expect(err).toBeInstanceOf(ApiError);
    expect(err.code).toBe("validation_failed");
    expect(err.message).toBe("Check the form.");
    expect(err.fields).toEqual({ quantity: "Must be whole." });
  });

  it("keeps details for preview_changed", () => {
    const err = parseErrorBody(409, { error: { code: "preview_changed", message: "Changed", details: { draft: { id: "d1" } } } });
    expect(err.details["draft"]).toEqual({ id: "d1" });
  });

  it("falls back for non-envelope bodies", () => {
    expect(parseErrorBody(401, null).code).toBe("not_authenticated");
    const e = parseErrorBody(502, "<html>");
    expect(e.code).toBe("http_error");
    expect(e.message).toMatch(/server/i);
  });
});

describe("readCookie", () => {
  it("reads a named cookie", () => {
    expect(readCookie("ts_csrf", "a=1; ts_csrf=abc%3D; b=2")).toBe("abc=");
    expect(readCookie("missing", "a=1")).toBeNull();
  });
});
