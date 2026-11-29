import { getItem, setItem } from "./storage";

export function randomId(): string {
  const c = globalThis.crypto;
  if (typeof c.randomUUID === "function") {
    try {
      return c.randomUUID();
    } catch {
      // randomUUID is unavailable outside secure contexts; fall through.
    }
  }
  const bytes = new Uint8Array(16);
  c.getRandomValues(bytes);
  bytes[6] = ((bytes[6] ?? 0) & 0x0f) | 0x40;
  bytes[8] = ((bytes[8] ?? 0) & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export function idempotencyKeyFor(draftId: string, revision: number): string {
  const key = `idem:${draftId}:${revision}`;
  const existing = getItem("session", key);
  if (existing) return existing;
  const fresh = randomId();
  setItem("session", key, fresh);
  return fresh;
}
