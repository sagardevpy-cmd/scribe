/* TradeScribe service worker.
 * Safe for frequent deploys:
 *  - Navigations: network-first; only when the network fails do we show /offline.html.
 *    index.html is never served from cache, so a new deploy is picked up on the next load.
 *  - /assets/*: content-hashed by Vite, so cache-first is safe (a new build has new file names).
 *  - /api/*, /webhooks/*, non-GET and cross-origin requests are never touched or cached.
 * Bump VERSION to drop every old cache.
 */
const VERSION = "v1";
const SHELL_CACHE = `ts-shell-${VERSION}`;
const ASSET_CACHE = `ts-assets-${VERSION}`;
const OFFLINE_URL = "/offline.html";
const PRECACHE = [OFFLINE_URL, "/icons/logo.svg", "/icons/icon-192.png"];
const MAX_ASSETS = 80;

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(SHELL_CACHE)
      .then((cache) => cache.addAll(PRECACHE.map((u) => new Request(u, { cache: "reload" }))))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const keep = new Set([SHELL_CACHE, ASSET_CACHE]);
      const names = await caches.keys();
      await Promise.all(names.filter((n) => n.startsWith("ts-") && !keep.has(n)).map((n) => caches.delete(n)));
      if (self.registration.navigationPreload) {
        try {
          await self.registration.navigationPreload.enable();
        } catch (_) {
          /* optional */
        }
      }
      await self.clients.claim();
    })(),
  );
});

async function trimAssets() {
  const cache = await caches.open(ASSET_CACHE);
  const keys = await cache.keys();
  for (let i = 0; i < keys.length - MAX_ASSETS; i++) await cache.delete(keys[i]);
}

async function handleNavigation(event) {
  try {
    const preloaded = await event.preloadResponse;
    if (preloaded) return preloaded;
    return await fetch(event.request);
  } catch (_) {
    const cache = await caches.open(SHELL_CACHE);
    return (await cache.match(OFFLINE_URL)) || new Response("Offline", { status: 503, headers: { "Content-Type": "text/plain" } });
  }
}

async function handleAsset(event) {
  const cache = await caches.open(ASSET_CACHE);
  const hit = await cache.match(event.request);
  if (hit) return hit;
  const response = await fetch(event.request);
  // The server answers unknown paths with index.html (200, text/html): never cache that as an asset.
  const type = response.headers.get("Content-Type") || "";
  if (response.ok && response.type === "basic" && !type.includes("text/html")) {
    const copy = response.clone();
    event.waitUntil(cache.put(event.request, copy).then(trimAssets));
  }
  return response;
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/webhooks/")) return;

  if (request.mode === "navigate") {
    event.respondWith(handleNavigation(event));
    return;
  }
  if (url.pathname.startsWith("/assets/")) {
    event.respondWith(handleAsset(event));
    return;
  }
  if (PRECACHE.includes(url.pathname)) {
    // Offline page and its logo: network first, cached copy when offline.
    event.respondWith(fetch(request).catch(() => caches.match(request, { cacheName: SHELL_CACHE }).then((r) => r || Response.error())));
  }
  // Everything else (manifest, other icons, sw.js itself) goes straight to the network.
});
