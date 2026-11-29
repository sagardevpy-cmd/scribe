import { useEffect, useRef } from "react";
import { Outlet, ScrollRestoration, useLocation } from "react-router";

export function RootLayout() {
  const location = useLocation();
  const previous = useRef(location.pathname);

  useEffect(() => {
    // Compare paths instead of a "first run" flag so StrictMode's double effect never steals initial focus.
    if (previous.current === location.pathname) return;
    previous.current = location.pathname;
    const id = window.setTimeout(() => {
      const heading = document.querySelector<HTMLElement>("main h1");
      if (heading) {
        if (!heading.hasAttribute("tabindex")) heading.setAttribute("tabindex", "-1");
        heading.focus({ preventScroll: true });
      }
    }, 50);
    return () => window.clearTimeout(id);
  }, [location.pathname]);

  return (
    <>
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-lg focus:bg-white focus:px-4 focus:py-3 focus:font-semibold focus:text-brand-900 focus:shadow-lg"
      >
        Skip to main content
      </a>
      <Outlet />
      <ScrollRestoration />
    </>
  );
}
