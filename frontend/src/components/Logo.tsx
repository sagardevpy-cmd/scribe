import { useId } from "react";

export function Logo({ size = 28 }: { size?: number }) {
  const uid = useId().replace(/:/g, "");
  const bg = `ts-logo-bg-${uid}`;
  const dot = `ts-logo-dot-${uid}`;
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false" className="shrink-0">
      <defs>
        <linearGradient id={bg} x1="0" y1="0" x2="32" y2="32" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#36322c" />
          <stop offset="1" stopColor="#141310" />
        </linearGradient>
        <linearGradient id={dot} x1="19" y1="19" x2="26" y2="26" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="#fcb84d" />
          <stop offset="1" stopColor="#f17f0b" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="9" fill={`url(#${bg})`} />
      <rect x="0.5" y="0.5" width="31" height="31" rx="8.5" fill="none" stroke="#fff" strokeOpacity="0.12" />
      <path d="M9 10h14M16 10v13" stroke="#fff" strokeWidth="3" strokeLinecap="round" />
      <circle cx="22.5" cy="22.5" r="3.75" fill={`url(#${dot})`} stroke="#141310" strokeWidth="1" />
    </svg>
  );
}
