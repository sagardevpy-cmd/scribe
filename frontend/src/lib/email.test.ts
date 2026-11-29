import { describe, expect, it } from "vitest";
import { isEmail, normaliseEmail } from "./email";

describe("email", () => {
  it("accepts ordinary addresses", () => {
    expect(isEmail("name@example.com")).toBe(true);
    expect(isEmail("  e2e+1@example.test ")).toBe(true);
  });
  it("rejects malformed addresses", () => {
    for (const v of ["", "name", "name@", "@example.com", "a b@example.com", "name@example"]) expect(isEmail(v)).toBe(false);
  });
  it("trims", () => {
    expect(normaliseEmail("  a@b.co ")).toBe("a@b.co");
  });
});
