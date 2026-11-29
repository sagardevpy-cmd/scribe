import type { ReactNode } from "react";
import { Link } from "react-router";
import { Logo } from "./Logo";

export function PublicShell({ children, wide = false }: { children: ReactNode; wide?: boolean }) {
  const width = wide ? "max-w-4xl" : "max-w-xl";
  return (
    <div className="flex min-h-dvh flex-col bg-stone-50">
      <header className="border-b border-stone-200 bg-white">
        <div className={`mx-auto flex min-h-16 items-center px-4 ${width}`}>
          <Link to="/" className="flex min-h-11 items-center gap-2 rounded-lg text-xl font-bold tracking-tight text-brand-900">
            <Logo size={30} />
            <span>
              Trade<span className="text-accent-700">Scribe</span>
            </span>
          </Link>
        </div>
      </header>
      <main id="main" className={`mx-auto w-full flex-1 px-4 py-8 ${width}`}>
        {children}
      </main>
      <footer className="border-t border-stone-200 bg-white px-4 py-4 text-sm text-stone-600">
        <div className={`mx-auto flex flex-wrap items-center justify-between gap-x-4 gap-y-1 ${width}`}>
          <span>© 2026 TradeScribe · Made by Team Dhwani</span>
          <span className="flex gap-4">
            <Link to="/privacy" className="inline-flex min-h-11 items-center underline underline-offset-4">
              Privacy
            </Link>
            <Link to="/terms" className="inline-flex min-h-11 items-center underline underline-offset-4">
              Terms
            </Link>
            <Link to="/contact" className="inline-flex min-h-11 items-center underline underline-offset-4">
              Contact
            </Link>
          </span>
        </div>
      </footer>
    </div>
  );
}
