import { useState, useSyncExternalStore } from "react";
import { Logo } from "../components/Logo";
import { getInstallState, getServerInstallState, isIos, isStandalone, promptInstall, subscribe } from "./installPrompt";

const DISMISS_KEY = "ts-install-dismissed-at";
const DISMISS_FOR_MS = 14 * 24 * 60 * 60 * 1000;

function recentlyDismissed(): boolean {
  try {
    const at = Number(localStorage.getItem(DISMISS_KEY) ?? "0");
    return Date.now() - at < DISMISS_FOR_MS;
  } catch {
    return false;
  }
}

function DownloadIcon({ className = "size-5" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={`shrink-0 ${className}`} fill="none" stroke="currentColor" strokeWidth={2.2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d="M12 3v12M7 10l5 5 5-5M5 21h14" />
    </svg>
  );
}

function ShareIcon({ className = "size-4" }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={`inline-block shrink-0 align-[-0.15em] ${className}`} fill="none" stroke="currentColor" strokeWidth={2.2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
      <path d="M12 3v12M8 7l4-4 4 4M6 11H5a1 1 0 0 0-1 1v8a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-8a1 1 0 0 0-1-1h-1" />
    </svg>
  );
}

function CloseIcon() {
  return (
    <svg viewBox="0 0 24 24" className="size-5 shrink-0" fill="none" stroke="currentColor" strokeWidth={2.2} strokeLinecap="round" aria-hidden="true" focusable="false">
      <path d="M18 6 6 18M6 6l12 12" />
    </svg>
  );
}

function IosHint({ tone }: { tone: "light" | "dark" }) {
  return (
    <p className={`text-sm leading-relaxed ${tone === "dark" ? "text-white/90" : "text-stone-700"}`}>
      Tap <ShareIcon /> <strong className="font-semibold">Share</strong>, then{" "}
      <strong className="font-semibold">Add to Home Screen</strong>.
    </p>
  );
}

type HintKind = "ios" | "inapp" | "android" | "desktop";

function hintKind(): HintKind {
  if (isIos()) return "ios";
  const ua = typeof navigator === "undefined" ? "" : navigator.userAgent;
  // WhatsApp / Instagram / Facebook in-app browsers cannot install apps.
  if (/WhatsApp|Instagram|FBAN|FBAV|; wv\)/i.test(ua)) return "inapp";
  if (/Android/i.test(ua)) return "android";
  return "desktop";
}

function ManualHint({ kind, tone }: { kind: HintKind; tone: "light" | "dark" }) {
  if (kind === "ios") return <IosHint tone={tone} />;
  const cls = `text-sm leading-relaxed ${tone === "dark" ? "text-white/90" : "text-stone-700"}`;
  const b = (t: string) => <strong className="font-semibold">{t}</strong>;
  if (kind === "inapp")
    return <p className={cls}>Open this page in {b("Chrome")} first (tap {b("⋮")} then {b("Open in Chrome")}), then tap {b("Install app")}.</p>;
  if (kind === "android")
    return <p className={cls}>In Chrome, tap the {b("⋮")} menu (top right), then {b("Install app")} or {b("Add to Home screen")}.</p>;
  return <p className={cls}>In Chrome or Edge, click the {b("install icon")} at the right of the address bar, or open the {b("⋮")} menu and choose {b("Install TradeScribe")}.</p>;
}

export interface InstallAppButtonProps {
  /**
   * "banner": a branded card with a dismiss button (Home / dashboard top).
   * "button": a compact secondary-style button (menus, settings, public header).
   * "card": a prominent white card with the app icon and a large Install button (landing page).
   */
  variant?: "banner" | "button" | "card";
  className?: string;
  /** Button colours for light or dark backgrounds (button variant only). */
  tone?: "light" | "dark";
}

/**
 * Offers "Install app" when the browser supports it (Chrome / Edge / Samsung on Android and desktop)
 * and step-by-step instructions everywhere else (iOS, in-app browsers, Chrome before it offers the prompt).
 * Renders nothing only when the app is already installed.
 */
export function InstallAppButton({ variant = "banner", className = "", tone = "light" }: InstallAppButtonProps) {
  const { canPrompt, installed } = useSyncExternalStore(subscribe, getInstallState, getServerInstallState);
  const [dismissed, setDismissed] = useState(() => variant === "banner" && recentlyDismissed());
  const [showIosHint, setShowIosHint] = useState(false);
  const [busy, setBusy] = useState(false);

  if (installed || isStandalone()) return null;
  // When the browser offers its own install prompt we use it; otherwise we show step-by-step instructions
  // for this browser instead of hiding the option (Chrome does not always fire beforeinstallprompt).
  const ios = !canPrompt;
  const kind = hintKind();

  const install = async () => {
    if (!canPrompt) {
      setShowIosHint((v) => !v);
      return;
    }
    setBusy(true);
    try {
      await promptInstall();
    } finally {
      setBusy(false);
    }
  };

  if (variant === "card") {
    return (
      <section
        aria-label="Install TradeScribe app"
        className={`animate-fade-up w-full max-w-md rounded-card bg-white p-4 text-stone-900 shadow-raised ring-1 ring-white/30 ${className}`}
        data-testid="install-card"
      >
        <div className="flex items-center gap-3">
          <div className="rounded-2xl bg-brand-50 p-1.5 ring-1 ring-brand-100">
            <Logo size={44} />
          </div>
          <div className="min-w-0 flex-1">
            <p className="text-base font-bold leading-snug text-brand-900">Install TradeScribe</p>
            <p className="text-sm leading-snug text-stone-600">
              Free Android app · full screen · <span lang="hi">फ़ोन पर ऐप की तरह</span>
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={install}
          disabled={busy}
          aria-expanded={ios ? showIosHint : undefined}
          className="press focus-ring mt-3 inline-flex min-h-12 w-full items-center justify-center gap-2 rounded-control bg-brand-900 px-4 text-base font-semibold text-white shadow-raised hover:bg-brand-800 disabled:opacity-70"
        >
          <DownloadIcon className="size-5" />
          Install app
        </button>
        {ios && showIosHint && (
          <div className="animate-fade-in mt-3 rounded-control border border-line bg-surface-muted px-3 py-2">
            <ManualHint kind={kind} tone="light" />
          </div>
        )}
      </section>
    );
  }

  if (variant === "button") {
    return (
      <div className={`flex flex-col items-start gap-2 ${className}`}>
        <button
          type="button"
          onClick={install}
          disabled={busy}
          aria-expanded={ios ? showIosHint : undefined}
          className={
            tone === "dark"
              ? "press focus-ring inline-flex min-h-11 items-center justify-center gap-2 rounded-control border border-white/40 bg-white/10 px-4 text-sm font-semibold text-white hover:bg-white/20 disabled:opacity-60"
              : "press focus-ring inline-flex min-h-11 items-center justify-center gap-2 rounded-control border border-line-strong bg-white px-4 text-sm font-semibold text-brand-800 shadow-card hover:border-brand-500 hover:bg-brand-50 active:bg-brand-100 disabled:opacity-60"
          }
        >
          <DownloadIcon className="size-4.5" />
          Install app
        </button>
        {ios && showIosHint && (
          <div className={`animate-fade-in max-w-sm rounded-control border px-3 py-2 ${tone === "dark" ? "border-white/25 bg-white/10" : "border-line bg-surface-muted"}`}>
            <ManualHint kind={kind} tone={tone} />
          </div>
        )}
      </div>
    );
  }

  if (dismissed) return null;

  const dismiss = () => {
    try {
      localStorage.setItem(DISMISS_KEY, String(Date.now()));
    } catch {
      /* private mode: dismiss for this session only */
    }
    setDismissed(true);
  };

  return (
    <section
      aria-label="Install TradeScribe app"
      className={`animate-fade-up relative overflow-hidden rounded-card bg-brand-hero text-white shadow-raised ${className}`}
    >
      <div className="relative flex items-start gap-3 p-4 pr-2 sm:items-center sm:gap-4 sm:p-5">
        <div className="rounded-2xl bg-white/10 p-1.5 ring-1 ring-white/20 shadow-card">
          <Logo size={40} />
        </div>
        <div className="min-w-0 flex-1">
          <p className="text-base font-semibold leading-snug">Install TradeScribe</p>
          {ios ? (
            <ManualHint kind={kind} tone="dark" />
          ) : (
            <p className="text-sm leading-relaxed text-white/85">
              Full screen, one tap from your home screen. <span lang="hi">फ़ोन पर ऐप की तरह।</span>
            </p>
          )}
          {!ios && (
            <button
              type="button"
              onClick={install}
              disabled={busy}
              className="press focus-ring mt-3 inline-flex min-h-11 items-center gap-2 rounded-control bg-white px-4 text-sm font-semibold text-brand-800 shadow-raised hover:bg-brand-50 disabled:opacity-70 sm:hidden"
            >
              <DownloadIcon className="size-4.5" />
              Install app
            </button>
          )}
        </div>
        {!ios && (
          <button
            type="button"
            onClick={install}
            disabled={busy}
            className="press focus-ring hidden min-h-11 shrink-0 items-center gap-2 rounded-control bg-white px-4 text-sm font-semibold text-brand-800 shadow-raised hover:bg-brand-50 disabled:opacity-70 sm:inline-flex"
          >
            <DownloadIcon className="size-4.5" />
            Install app
          </button>
        )}
        <button
          type="button"
          onClick={dismiss}
          aria-label="Dismiss install suggestion"
          className="press focus-ring inline-flex size-11 shrink-0 items-center justify-center rounded-full text-white/80 hover:bg-white/10 hover:text-white"
        >
          <CloseIcon />
        </button>
      </div>
    </section>
  );
}
