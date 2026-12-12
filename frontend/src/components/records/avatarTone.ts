export type AvatarTone = "farmer" | "buyer" | "both" | "neutral";

export function initialsOf(name: string | null | undefined): string {
  const words = (name ?? "")
    .replace(/\(.*?\)/g, " ")
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  const firstWord = words[0];
  if (!firstWord) return "?";
  const lastWord = words.length > 1 ? (words[words.length - 1] ?? "") : "";
  const first = Array.from(firstWord)[0] ?? "";
  const last = Array.from(lastWord)[0] ?? "";
  return (first + last).toUpperCase();
}

export function toneForRoles(roles: readonly string[] | null | undefined): AvatarTone {
  const r = roles ?? [];
  const f = r.includes("farmer");
  const b = r.includes("buyer");
  if (f && b) return "both";
  if (f) return "farmer";
  if (b) return "buyer";
  return "neutral";
}
