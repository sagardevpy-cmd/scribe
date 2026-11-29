import { describe, expect, it } from "vitest";
import { canonicalPartyIds, isFieldError, KNOWN_ERROR_CODES, parseErrorBody } from "./client";

describe("party_merged handling", () => {
  const err = parseErrorBody(422, {
    error: {
      code: "party_merged",
      message: "A selected party was merged into another; use the kept party.",
      details: { fields: { buyer_id: "This party was merged into B-002; use B-002 instead." }, canonical_party_ids: { buyer_id: "kept-id" } },
    },
  });

  it("is treated like validation_failed with per-field messages", () => {
    expect(isFieldError(err)).toBe(true);
    expect(err.fields["buyer_id"]).toContain("B-002");
    expect(isFieldError(parseErrorBody(422, { error: { code: "validation_failed", message: "x", details: {} } }))).toBe(true);
    expect(isFieldError(parseErrorBody(409, { error: { code: "stale_revision", message: "x" } }))).toBe(false);
  });

  it("exposes the kept party ids", () => {
    expect(canonicalPartyIds(err)).toEqual({ buyer_id: "kept-id" });
    expect(canonicalPartyIds(new Error("x"))).toEqual({});
  });

  it("knows the slice 2-4 error codes", () => {
    for (const code of ["party_merged", "already_amended", "day_already_closed", "too_long", "idempotency_conflict", "not_configured", "unsupported_audio"]) {
      expect(KNOWN_ERROR_CODES).toContain(code);
    }
  });
});
