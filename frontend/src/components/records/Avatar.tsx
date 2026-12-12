/**
 * Initials avatar for parties (farmers and buyers). Purely decorative: the
 * name is always rendered as text next to it, so the avatar is aria-hidden.
 * Colour is derived from the role (farmer = green, buyer = saffron/amber,
 * both = blended) so lists scan quickly; all pairs meet 4.5:1 contrast.
 */
import { initialsOf, type AvatarTone } from "./avatarTone";

const TONES: Record<AvatarTone, string> = {
  farmer: "bg-gradient-to-br from-brand-50 to-brand-100 text-brand-800 ring-brand-200",
  buyer: "bg-gradient-to-br from-accent-50 to-accent-100 text-accent-900 ring-accent-200",
  both: "bg-gradient-to-br from-brand-50 to-accent-100 text-brand-900 ring-brand-200",
  neutral: "bg-surface-sunken text-stone-700 ring-line",
};

const SIZES = {
  sm: "size-9 text-sm",
  md: "size-11 text-base",
  lg: "size-14 text-xl",
} as const;

export function Avatar({ name, tone = "neutral", size = "md" }: { name: string | null | undefined; tone?: AvatarTone; size?: keyof typeof SIZES }) {
  return (
    <span aria-hidden="true" className={`inline-flex shrink-0 items-center justify-center rounded-full font-bold tracking-tight ring-1 ring-inset select-none ${SIZES[size]} ${TONES[tone]}`}>
      {initialsOf(name)}
    </span>
  );
}

/** Small decorative chevron shown at the end of tappable list rows. */
export function RowChevron() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 20 20"
      className="size-5 shrink-0 text-stone-400 transition-transform duration-200 group-hover:translate-x-0.5 group-hover:text-brand-700 motion-reduce:transition-none"
    >
      <path d="M7.5 4.5 13 10l-5.5 5.5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
