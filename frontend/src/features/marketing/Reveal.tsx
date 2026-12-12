import { useEffect, useRef, useState, type ReactNode } from "react";

/**
 * Fades + lifts its children in the first time they scroll into view.
 * Content is fully visible (no hidden state) when IntersectionObserver is missing,
 * the user prefers reduced motion, or the page is driven by automation (screenshots, axe).
 */
function shouldAnimate() {
  if (typeof window === "undefined" || !("IntersectionObserver" in window)) return false;
  if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return false;
  if (typeof navigator !== "undefined" && navigator.webdriver) return false;
  return true;
}

export function Reveal({ children, className = "", delay = 0 }: { children: ReactNode; className?: string; delay?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<"static" | "hidden" | "shown">(() => (shouldAnimate() ? "hidden" : "static"));

  useEffect(() => {
    if (state !== "hidden") return;
    const el = ref.current;
    if (!el) return;
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setState("shown");
          io.disconnect();
        }
      },
      { rootMargin: "0px 0px -8% 0px", threshold: 0.05 },
    );
    io.observe(el);
    return () => io.disconnect();
  }, [state]);

  const motion =
    state === "static"
      ? ""
      : `transition-[opacity,translate] duration-700 ease-out-soft ${state === "shown" ? "opacity-100 translate-y-0" : "opacity-0 translate-y-6"}`;
  return (
    <div ref={ref} className={`${motion} ${className}`} style={delay && state !== "static" ? { transitionDelay: `${delay}ms` } : undefined}>
      {children}
    </div>
  );
}
