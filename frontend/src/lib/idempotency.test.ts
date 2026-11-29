import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { idempotencyKeyFor, randomId } from "./idempotency";
import { clearScopedState } from "./storage";

class MemoryStorage {
  private data = new Map<string, string>();
  get length() {
    return this.data.size;
  }
  key(i: number) {
    return [...this.data.keys()][i] ?? null;
  }
  getItem(k: string) {
    return this.data.get(k) ?? null;
  }
  setItem(k: string, v: string) {
    this.data.set(k, v);
  }
  removeItem(k: string) {
    this.data.delete(k);
  }
}

describe("idempotencyKeyFor", () => {
  beforeEach(() => {
    (globalThis as { window?: unknown }).window = { localStorage: new MemoryStorage(), sessionStorage: new MemoryStorage() };
  });
  afterEach(() => {
    delete (globalThis as { window?: unknown }).window;
  });

  it("reuses the same key for retries of one draft revision", () => {
    const a = idempotencyKeyFor("d1", 1);
    expect(idempotencyKeyFor("d1", 1)).toBe(a);
  });

  it("uses a new key for a new revision or draft", () => {
    const a = idempotencyKeyFor("d1", 1);
    expect(idempotencyKeyFor("d1", 2)).not.toBe(a);
    expect(idempotencyKeyFor("d2", 1)).not.toBe(a);
  });

  it("is cleared on sign out", () => {
    const a = idempotencyKeyFor("d1", 1);
    clearScopedState();
    expect(idempotencyKeyFor("d1", 1)).not.toBe(a);
  });
});

describe("randomId", () => {
  it("produces UUID v4 shaped ids", () => {
    expect(randomId()).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  });
});
