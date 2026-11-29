import { describe, expect, it } from "vitest";
import { formatPaise, groupIndian, paiseSign, paiseToRupeeInput, rupeesToPaise } from "./money";

describe("groupIndian", () => {
  it.each([
    ["0", "0"],
    ["999", "999"],
    ["1000", "1,000"],
    ["13220", "13,220"],
    ["100000", "1,00,000"],
    ["12345678", "1,23,45,678"],
    ["1234567890123", "12,34,56,78,90,123"],
  ])("%s -> %s", (input, expected) => {
    expect(groupIndian(input)).toBe(expected);
  });
});

describe("formatPaise", () => {
  it.each([
    ["1322000", "₹13,220.00"],
    ["408000", "₹4,080.00"],
    ["0", "₹0.00"],
    ["5", "₹0.05"],
    ["99", "₹0.99"],
    ["100", "₹1.00"],
    ["-250050", "-₹2,500.50"],
    ["+250050", "₹2,500.50"],
    ["-0", "₹0.00"],
    ["000123", "₹1.23"],
    ["900719925474099312345", "₹90,07,19,92,54,74,09,93,123.45"],
  ])("%s -> %s", (input, expected) => {
    expect(formatPaise(input)).toBe(expected);
  });

  it("shows a plus sign only when asked", () => {
    expect(formatPaise("100", { signed: true })).toBe("+₹1.00");
    expect(formatPaise("0", { signed: true })).toBe("₹0.00");
  });

  it("refuses non-integer strings instead of guessing", () => {
    expect(formatPaise("12.5")).toBe("—");
    expect(formatPaise("1e5")).toBe("—");
    expect(formatPaise(null)).toBe("—");
  });

  it("keeps exact digits beyond float precision", () => {
    expect(formatPaise("12345678901234567")).toBe("₹12,34,56,78,90,12,345.67");
  });
});

describe("paiseSign", () => {
  it("reads sign from strings", () => {
    expect(paiseSign("-1")).toBe(-1);
    expect(paiseSign("0")).toBe(0);
    expect(paiseSign("-000")).toBe(0);
    expect(paiseSign("42")).toBe(1);
  });
});

describe("rupeesToPaise", () => {
  it.each([
    ["2000", "200000"],
    ["2,000", "200000"],
    ["₹ 2,000.5", "200050"],
    ["0.05", "5"],
    ["0010.10", "1010"],
    ["13220.00", "1322000"],
  ])("%s -> %s", (input, expected) => {
    expect(rupeesToPaise(input)).toEqual({ ok: true, paise: expected });
  });

  it("rejects zero unless allowed", () => {
    expect(rupeesToPaise("0").ok).toBe(false);
    expect(rupeesToPaise("0", { allowZero: true })).toEqual({ ok: true, paise: "0" });
    expect(rupeesToPaise("0.00", { allowZero: true })).toEqual({ ok: true, paise: "0" });
  });

  it.each(["", "abc", "1.234", "-5", "1e3", "12.", ".5", "1 000 000 000 000"])("rejects %j", (input) => {
    expect(rupeesToPaise(input).ok).toBe(false);
  });

  it("round-trips with paiseToRupeeInput", () => {
    expect(paiseToRupeeInput("200050")).toBe("2000.50");
    expect(paiseToRupeeInput("200000")).toBe("2000");
    expect(paiseToRupeeInput("5")).toBe("0.05");
  });
});
