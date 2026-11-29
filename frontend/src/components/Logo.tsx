export function Logo({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect width="32" height="32" rx="7" fill="#14532d" />
      <path d="M9 10h14M16 10v13M11 23h10" stroke="#fff" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}
