import { useCallback, useEffect, useState } from "react";
import { getItem, setItem } from "../../lib/storage";
import { SITE_COPY, type SiteLang } from "./copy";

const KEY = "site_lang";
const EVENT = "ts-site-lang";

function read(): SiteLang {
  return getItem("local", KEY) === "hi" ? "hi" : "en";
}

/** Public-site language (en/hi), remembered on this device; storage failures fall back to English. */
export function useSiteLang() {
  const [lang, setLang] = useState<SiteLang>(read);
  useEffect(() => {
    const sync = () => setLang(read());
    window.addEventListener(EVENT, sync);
    return () => window.removeEventListener(EVENT, sync);
  }, []);
  useEffect(() => {
    document.documentElement.lang = lang;
    return () => {
      document.documentElement.lang = "en";
    };
  }, [lang]);
  const toggle = useCallback(() => {
    const next: SiteLang = read() === "hi" ? "en" : "hi";
    setItem("local", KEY, next);
    setLang(next);
    window.dispatchEvent(new Event(EVENT));
  }, []);
  return { lang, t: SITE_COPY[lang], toggle };
}
