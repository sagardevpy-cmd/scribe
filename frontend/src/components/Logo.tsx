export function Logo({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect width="32" height="32" rx="8" fill="#0a523c" />
      <path d="M9 10h14M16 10v13" stroke="#fff" strokeWidth="3" strokeLinecap="round" />
      <circle cx="22.5" cy="22.5" r="3.5" fill="#fb923c" />
    </svg>
  );
}
