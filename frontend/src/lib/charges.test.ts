import { describe, expect, it } from "vitest";
import type { Charges } from "../api/types";
import { snapshotCharges } from "./charges";

const ws: Charges = {
  commission: { payer: "none", farmer_percent: "0", buyer_percent: "0" },
  labour: { basis: "none" },
  transport: { basis: "per_lot_confirmed", payer: "farmer" },
};

describe("snapshotCharges", () => {
  it("prefers the lot snapshot over current settings", () => {
    const r = snapshotCharges({ labour: { basis: "flat_per_lot", payer: "farmer" }, transport: { basis: "none" } }, ws);
    expect(r.labour?.basis).toBe("flat_per_lot");
    expect(r.transport?.basis).toBe("none");
  });
  it("falls back to workspace settings", () => {
    const r = snapshotCharges({}, ws);
    expect(r.transport?.basis).toBe("per_lot_confirmed");
  });
});
