import { describe, expect, it } from "vitest";
import { formatDate, minutesUntil, todayInKolkata } from "./format";

describe("todayInKolkata", () => {
  it("uses the Asia/Kolkata business day", () => {
    expect(todayInKolkata(new Date("2026-11-29T19:00:00Z"))).toBe("2026-11-30");
    expect(todayInKolkata(new Date("2026-11-29T18:00:00Z"))).toBe("2026-11-29");
  });
});

describe("formatDate", () => {
  it("formats business dates without shifting the day", () => {
    expect(formatDate("2026-04-01")).toBe("1 Apr 2026");
  });
});

describe("minutesUntil", () => {
  it("counts whole minutes", () => {
    const now = Date.parse("2026-11-29T10:00:00Z");
    expect(minutesUntil("2026-11-29T10:30:00Z", now)).toBe(30);
    expect(minutesUntil("2026-11-29T09:59:00Z", now)).toBe(-1);
  });
});
