import type { ReactNode } from "react";
import { Link } from "react-router";
import { Logo } from "./Logo";

export function PublicShell({ children, wide = false }: { children: ReactNode; wide?: boolean }) {
  return (
    <div className="flex min-h-dvh flex-col">
      <header className="border-b border-stone-200 bg-white">
        <div className={`mx-auto flex min-h-14 items-center px-4 ${wide ? "max-w-4xl" : "max-w-xl"}`}>
          <Link to="/" className="flex min-h-11 items-center gap-2 rounded-lg text-lg font-bold text-brand-900">
            <Logo />
            TradeScribe
          </Link>
        </div>
      </header>
      <main id="main" className={`mx-auto w-full flex-1 px-4 py-6 ${wide ? "max-w-4xl" : "max-w-xl"}`}>
        {children}
      </main>
      <footer className="border-t border-stone-200 bg-white px-4 py-4 text-center text-sm text-stone-600">
        TradeScribe — bookkeeping for mandi commission agents, munims and brokers.
      </footer>
    </div>
  );
}
