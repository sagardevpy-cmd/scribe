import { useState, type ReactNode } from "react";
import { Link } from "react-router";
import { Logo } from "../../components/Logo";
import { InstallAppButton } from "../../pwa/InstallAppButton";
import { useSiteLang } from "./useSiteLang";

const BTN = "inline-flex min-h-11 items-center justify-center rounded-xl px-4 font-semibold transition-colors";

export function LangToggle({ className = "" }: { className?: string }) {
  const { lang, t, toggle } = useSiteLang();
  return (
    <button
      type="button"
      onClick={toggle}
      lang={lang === "en" ? "hi" : "en"}
      aria-label={t.langToggleLabel}
      className={`${BTN} border border-stone-300 bg-white text-stone-800 hover:border-brand-700 ${className}`}
      data-testid="lang-toggle"
    >
      {t.langToggle}
    </button>
  );
}

function Wordmark() {
  return (
    <Link to="/" className="flex min-h-11 shrink-0 items-center gap-2 rounded-lg text-lg font-bold tracking-tight text-brand-900 sm:text-xl">
      <Logo size={28} />
      <span>
        Trade<span className="text-accent-700">Scribe</span>
      </span>
    </Link>
  );
}

export function SiteHeader() {
  const { t } = useSiteLang();
  const [open, setOpen] = useState(false);
  const links = [
    { href: "/#how", label: t.nav.how },
    { href: "/#features", label: t.nav.features },
    { href: "/#languages", label: t.nav.languages },
    { href: "/#faq", label: t.nav.faq },
  ];
  return (
    <header className="sticky top-0 z-30 glass border-b border-line">
      <div className="mx-auto flex min-h-16 max-w-6xl min-w-0 items-center gap-3 px-4">
        <Wordmark />
        <nav aria-label="Site" className="ml-4 hidden lg:block">
          <ul className="flex items-center gap-1">
            {links.map((l) => (
              <li key={l.href}>
                <a
                  href={l.href}
                  className="inline-flex min-h-11 items-center rounded-lg px-3 font-medium text-stone-700 hover:bg-stone-100 hover:text-brand-900"
                >
                  {l.label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <div className="ml-auto hidden items-center gap-2 lg:flex">
          <LangToggle />
          <Link to="/login" className={`${BTN} text-brand-900 hover:bg-brand-50`}>
            {t.login}
          </Link>
          <Link
            to="/signup"
            className={`${BTN} press bg-gradient-to-b from-brand-600 to-brand-800 text-white shadow-brand hover:from-brand-700 hover:to-brand-900`}
          >
            {t.startFree}
          </Link>
        </div>
        <div className="ml-auto flex items-center gap-2 lg:hidden">
          <span className="hidden min-[400px]:block">
            <Link to="/signup" className={`${BTN} bg-brand-800 px-3 whitespace-nowrap text-white hover:bg-brand-900`}>
              {t.startFree}
            </Link>
          </span>
          <button
            type="button"
            className={`${BTN} min-w-11 border border-stone-300 bg-white px-3 text-stone-800`}
            aria-expanded={open}
            aria-controls="site-menu"
            onClick={() => setOpen((v) => !v)}
          >
            <span className="sr-only">Menu</span>
            <svg viewBox="0 0 24 24" className="size-6" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
              {open ? <path d="M6 6l12 12M18 6L6 18" /> : <path d="M4 7h16M4 12h16M4 17h16" />}
            </svg>
          </button>
        </div>
      </div>
      {open ? (
        <div id="site-menu" className="border-t border-stone-200 bg-white px-4 pb-4 lg:hidden">
          <nav aria-label="Site menu">
            <ul className="flex flex-col py-2">
              {links.map((l) => (
                <li key={l.href}>
                  <a
                    href={l.href}
                    onClick={() => setOpen(false)}
                    className="flex min-h-12 items-center rounded-lg px-2 text-lg font-medium text-stone-800 hover:bg-stone-100"
                  >
                    {l.label}
                  </a>
                </li>
              ))}
            </ul>
          </nav>
          <div className="grid grid-cols-2 gap-2">
            <Link to="/login" className={`${BTN} border-2 border-brand-800 text-brand-900`}>
              {t.login}
            </Link>
            <LangToggle />
          </div>
          <InstallAppButton variant="button" className="mt-3" />
        </div>
      ) : null}
    </header>
  );
}

export function SiteFooter() {
  const { t } = useSiteLang();
  const link = "inline-flex min-h-11 items-center text-stone-300 hover:text-white";
  return (
    <footer className="bg-brand-950 text-stone-300">
      <div className="mx-auto grid max-w-6xl gap-8 px-4 py-10 sm:grid-cols-[2fr_1fr_1fr]">
        <div>
          <p className="flex items-center gap-2 text-xl font-bold text-white">
            <Logo size={28} /> TradeScribe
          </p>
          <p className="mt-2 max-w-sm text-stone-300">{t.footer.tagline}</p>
          <p className="mt-4 text-sm text-stone-400">{t.footer.made}</p>
        </div>
        <nav aria-label="Product">
          <h2 className="font-semibold text-white">{t.footer.product}</h2>
          <ul className="mt-2">
            <li>
              <a className={link} href="/#how">
                {t.nav.how}
              </a>
            </li>
            <li>
              <a className={link} href="/#features">
                {t.nav.features}
              </a>
            </li>
            <li>
              <a className={link} href="/#faq">
                {t.nav.faq}
              </a>
            </li>
            <li>
              <Link className={link} to="/signup">
                {t.startFree}
              </Link>
            </li>
          </ul>
        </nav>
        <nav aria-label="Company">
          <h2 className="font-semibold text-white">{t.footer.company}</h2>
          <ul className="mt-2">
            <li>
              <Link className={link} to="/privacy">
                {t.footer.privacy}
              </Link>
            </li>
            <li>
              <Link className={link} to="/terms">
                {t.footer.terms}
              </Link>
            </li>
            <li>
              <Link className={link} to="/contact">
                {t.footer.contact}
              </Link>
            </li>
          </ul>
        </nav>
      </div>
      <div className="border-t border-white/10 px-4 py-4 text-center text-sm text-stone-400">{t.footer.copyright}</div>
    </footer>
  );
}

export function SiteShell({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-dvh flex-col bg-white">
      <SiteHeader />
      <main id="main" className="flex-1">
        {children}
      </main>
      <SiteFooter />
    </div>
  );
}
