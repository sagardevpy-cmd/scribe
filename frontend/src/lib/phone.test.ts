import { describe, expect, it } from "vitest";
import { isOtpCode, normalisePhone } from "./phone";

describe("normalisePhone", () => {
  it("builds +91 numbers from 10 digits", () => {
    expect(normalisePhone("+91", "98123 45678")).toEqual({ ok: true, e164: "+919812345678" });
    expect(normalisePhone("91", "09812345678")).toEqual({ ok: true, e164: "+919812345678" });
    expect(normalisePhone("+91", "919812345678")).toEqual({ ok: true, e164: "+919812345678" });
  });
  it("accepts a full international number typed in the number box", () => {
    expect(normalisePhone("+91", "+14155550123")).toEqual({ ok: true, e164: "+14155550123" });
  });
  it("rejects bad Indian numbers", () => {
    expect(normalisePhone("+91", "12345").ok).toBe(false);
    expect(normalisePhone("+91", "5812345678").ok).toBe(false);
    expect(normalisePhone("+91", "98123abc78").ok).toBe(false);
  });
  it("accepts other country codes", () => {
    expect(normalisePhone("+44", "7700900123")).toEqual({ ok: true, e164: "+447700900123" });
    expect(normalisePhone("x", "7700900123").ok).toBe(false);
  });
});

describe("isOtpCode", () => {
  it("requires exactly six digits", () => {
    expect(isOtpCode("123456")).toBe(true);
    expect(isOtpCode("12345")).toBe(false);
    expect(isOtpCode("12345a")).toBe(false);
  });
});
