export type PhoneCheck = { ok: true; e164: string } | { ok: false; error: string };

const COUNTRY_RE = /^\+?([1-9]\d{0,2})$/;

export function normalisePhone(countryCode: string, number: string): PhoneCheck {
  const cc = COUNTRY_RE.exec(countryCode.trim());
  if (!cc) return { ok: false, error: "Enter a country code like +91." };
  const code = cc[1] ?? "";
  let digits = number.replace(/[\s\-().]/g, "");
  if (digits.startsWith("+")) {
    if (!/^\+[1-9]\d{7,14}$/.test(digits)) return { ok: false, error: "Enter a full phone number, for example +919812345678." };
    return validateFull(digits);
  }
  if (!/^\d+$/.test(digits)) return { ok: false, error: "Use digits only." };
  if (code === "91") {
    if (digits.length === 11 && digits.startsWith("0")) digits = digits.slice(1);
    if (digits.length === 12 && digits.startsWith("91")) digits = digits.slice(2);
  }
  return validateFull(`+${code}${digits}`);
}

function validateFull(e164: string): PhoneCheck {
  if (e164.startsWith("+91")) {
    const local = e164.slice(3);
    if (!/^[6-9]\d{9}$/.test(local)) {
      return { ok: false, error: "Indian mobile numbers have 10 digits and start with 6, 7, 8 or 9." };
    }
    return { ok: true, e164 };
  }
  if (!/^\+[1-9]\d{7,14}$/.test(e164)) return { ok: false, error: "Enter a valid phone number with country code." };
  return { ok: true, e164 };
}

export function isOtpCode(value: string): boolean {
  return /^\d{6}$/.test(value);
}
