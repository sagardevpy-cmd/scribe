import { describe, expect, it } from "vitest";
import { clampToToday, isIsoDate, longDate, shiftDate } from "./day";

describe("day helpers", () => {
  it("validates real calendar dates only", () => {
    expect(isIsoDate("2026-11-29")).toBe(true);
    expect(isIsoDate("2026-02-30")).toBe(false);
    expect(isIsoDate("29-11-2026")).toBe(false);
    expect(isIsoDate(null)).toBe(false);
  });
  it("shifts across month and year boundaries", () => {
    expect(shiftDate("2026-03-01", -1)).toBe("2026-02-28");
    expect(shiftDate("2026-12-31", 1)).toBe("2027-01-01");
  });
  it("never goes past today", () => {
    expect(clampToToday("2026-12-01", "2026-11-29")).toBe("2026-11-29");
    expect(clampToToday("2026-11-01", "2026-11-29")).toBe("2026-11-01");
  });
  it("formats a business date without timezone drift", () => {
    expect(longDate("2026-11-29")).toContain("29 November 2026");
  });
});
