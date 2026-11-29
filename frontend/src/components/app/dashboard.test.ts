import { lenaDena, netToUs } from "./balance";
import { describe, expect, it } from "vitest";
import { greetingFor, isZeroDecimal, longDateKolkata, stockByUnit, sumDecimals } from "./dashboard";

describe("sumDecimals", () => {
  it("adds exact decimals without float drift", () => {
    expect(sumDecimals(["0.1", "0.2"])).toBe("0.3");
    expect(sumDecimals(["12.5", "7.25", "0.25"])).toBe("20");
    expect(sumDecimals(["40", "-15.5"])).toBe("24.5");
    expect(sumDecimals([])).toBe("0");
  });
  it("ignores malformed values", () => {
    expect(sumDecimals(["10", "abc", ""])).toBe("10");
  });
});

describe("stockByUnit", () => {
  it("groups open stock by unit and skips empty lots", () => {
    expect(
      stockByUnit([
        { unit: "crate", available_quantity: "40" },
        { unit: "kg", available_quantity: "12.5" },
        { unit: "crate", available_quantity: "15" },
        { unit: "bag", available_quantity: "0" },
      ]),
    ).toEqual([
      { unit: "crate", quantity: "55" },
      { unit: "kg", quantity: "12.5" },
    ]);
  });
  it("detects zero", () => {
    expect(isZeroDecimal("0.000")).toBe(true);
    expect(isZeroDecimal("0.5")).toBe(false);
  });
});

describe("Kolkata dates", () => {
  it("uses Asia/Kolkata for the greeting and date", () => {
    const t = new Date("2026-11-28T20:00:00Z");
    expect(greetingFor(t)).toBe("Good morning");
    expect(longDateKolkata(t)).toContain("29");
  });
});

import { directionalPaise, formatBalanceForKey } from "./balance";

describe("directional balances", () => {
  it("never renders a minus sign; shows magnitude and direction", () => {
    expect(directionalPaise("-20000", "farmer owes you")).toEqual({ amount: "₹200.00", direction: "farmer owes you" });
    expect(directionalPaise("20000", "x")).toEqual({ amount: "₹200.00", direction: null });
    expect(formatBalanceForKey("farmer_payable_paise", "-20000")).toBe("₹200.00 (farmer owes you)");
    expect(formatBalanceForKey("buyer_receivable_paise", "-150")).toBe("₹1.50 (you owe the buyer)");
    expect(formatBalanceForKey("gross_paise", "500")).toBe("₹5.00");
  });
});

describe("lenaDena", () => {
  it("shows direction words instead of minus signs", () => {
    expect(lenaDena("150000")).toEqual({ amount: "₹1,500.00", direction: "lena" });
    expect(lenaDena("-1234500")).toEqual({ amount: "₹12,345.00", direction: "dena" });
    expect(lenaDena("0").direction).toBe("settled");
  });
  it("nets every account from our side", () => {
    expect(netToUs({ buyer_receivable_paise: "1000", party_credit_paise: "300" })).toBe("700");
    expect(netToUs({ farmer_payable_paise: "5000", farmer_advance_paise: "2000" })).toBe("-3000");
  });
});
