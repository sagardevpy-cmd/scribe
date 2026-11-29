import type { Charges, LabourCharge, TransportCharge } from "../api/types";

function isObj(v: unknown): v is Record<string, unknown> {
  return Boolean(v) && typeof v === "object" && !Array.isArray(v);
}

export function snapshotCharges(snapshot: unknown, fallback: Charges | undefined): { labour?: LabourCharge; transport?: TransportCharge } {
  const out: { labour?: LabourCharge; transport?: TransportCharge } = {};
  if (isObj(snapshot)) {
    const l = snapshot["labour"];
    const t = snapshot["transport"];
    if (isObj(l) && typeof l["basis"] === "string") out.labour = l as unknown as LabourCharge;
    if (isObj(t) && typeof t["basis"] === "string") out.transport = t as unknown as TransportCharge;
  }
  if (!out.labour && fallback) out.labour = fallback.labour;
  if (!out.transport && fallback) out.transport = fallback.transport;
  return out;
}
