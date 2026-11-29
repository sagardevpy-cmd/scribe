import { describe, expect, it } from "vitest";
import { compareDecimal, formatQuantity, validatePercent, validateQuantity, validateRate } from "./decimal";

describe("validateQuantity", () => {
  it("accepts whole container counts", () => {
    expect(validateQuantity("40", "crate")).toEqual({ ok: true, value: "40" });
    expect(validateQuantity("007", "bag")).toEqual({ ok: true, value: "7" });
  });

  it("rejects fractional container counts", () => {
    expect(validateQuantity("40.5", "crate").ok).toBe(false);
    expect(validateQuantity("1.0", "peti").ok).toBe(false);
  });

  it("accepts weight decimals up to 3 places", () => {
    expect(validateQuantity("12.5", "kg")).toEqual({ ok: true, value: "12.5" });
    expect(validateQuantity("0.125", "quintal")).toEqual({ ok: true, value: "0.125" });
    expect(validateQuantity("3.100", "kg")).toEqual({ ok: true, value: "3.1" });
  });

  it.each(["", "0", "0.000", "-1", "1e3", "1.2345", "abc", "1,000"])("rejects %j for kg", (input) => {
    expect(validateQuantity(input, "kg").ok).toBe(false);
  });
});

describe("validatePercent", () => {
  it("accepts sensible percents", () => {
    expect(validatePercent("6")).toEqual({ ok: true, value: "6" });
    expect(validatePercent("2.50")).toEqual({ ok: true, value: "2.5" });
    expect(validatePercent("100")).toEqual({ ok: true, value: "100" });
  });
  it("rejects zero, >100 and junk", () => {
    expect(validatePercent("0").ok).toBe(false);
    expect(validatePercent("0", { allowZero: true })).toEqual({ ok: true, value: "0" });
    expect(validatePercent("100.01").ok).toBe(false);
    expect(validatePercent("6%").ok).toBe(false);
    expect(validatePercent("1.234").ok).toBe(false);
  });
});

describe("validateRate", () => {
  it("accepts rupee rates", () => {
    expect(validateRate("5")).toEqual({ ok: true, value: "5" });
    expect(validateRate("5.50")).toEqual({ ok: true, value: "5.5" });
  });
  it("rejects zero and junk", () => {
    expect(validateRate("0").ok).toBe(false);
    expect(validateRate("5.555").ok).toBe(false);
    expect(validateRate("").ok).toBe(false);
  });
});

describe("compareDecimal", () => {
  it("compares without floats", () => {
    expect(compareDecimal("10", "9.999")).toBe(1);
    expect(compareDecimal("0.1", "0.10")).toBe(0);
    expect(compareDecimal("0.09", "0.1")).toBe(-1);
    expect(compareDecimal("12345678901234567890", "12345678901234567891")).toBe(-1);
  });
});

describe("formatQuantity", () => {
  it("pluralises units", () => {
    expect(formatQuantity("40", "crate")).toBe("40 crates");
    expect(formatQuantity("1", "crate")).toBe("1 crate");
    expect(formatQuantity("12.500", "kg")).toBe("12.5 kg");
  });
});
