const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function normaliseEmail(raw: string): string {
  return raw.trim();
}

export function isEmail(raw: string): boolean {
  const v = raw.trim();
  return v.length <= 254 && EMAIL_RE.test(v);
}

export const MIN_PASSWORD_LENGTH = 8;
