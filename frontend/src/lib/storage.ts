const PREFIX = "ts:";

function safe<T>(fn: () => T, fallback: T): T {
  try {
    return fn();
  } catch {
    return fallback;
  }
}

function store(kind: "local" | "session"): Storage | null {
  return safe(() => (kind === "local" ? window.localStorage : window.sessionStorage), null);
}

export function getItem(kind: "local" | "session", key: string): string | null {
  return safe(() => store(kind)?.getItem(PREFIX + key) ?? null, null);
}

export function setItem(kind: "local" | "session", key: string, value: string): void {
  safe(() => store(kind)?.setItem(PREFIX + key, value), undefined);
}

export function removeItem(kind: "local" | "session", key: string): void {
  safe(() => store(kind)?.removeItem(PREFIX + key), undefined);
}

export function clearScopedState(): void {
  for (const kind of ["local", "session"] as const) {
    safe(() => {
      const s = store(kind);
      if (!s) return;
      const keys: string[] = [];
      for (let i = 0; i < s.length; i += 1) {
        const k = s.key(i);
        if (k?.startsWith(PREFIX)) keys.push(k);
      }
      keys.forEach((k) => s.removeItem(k));
    }, undefined);
  }
}

export const lastWorkspace = {
  get: () => getItem("local", "last_workspace"),
  set: (id: string) => setItem("local", "last_workspace", id),
};

export const returnTo = {
  get: () => getItem("session", "return_to"),
  set: (path: string) => setItem("session", "return_to", path),
  take: () => {
    const v = getItem("session", "return_to");
    removeItem("session", "return_to");
    return v && v.startsWith("/") && !v.startsWith("//") ? v : null;
  },
};
