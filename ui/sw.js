// The service worker: the page opens without a connection. Served from the
// root, so it covers the whole site. Always the network first, the stored copy
// only when there is no connection.
//
// Only the page's own static files are handled and stored, so never `/api/`,
// `/config.json` or the login. A request with any query but the touch switch is
// left alone, so no seat id or token gets into the store.

const CACHE = "mcm-shell";
/** `/<game id>/x` is the same file as `/x` (`app.py`'s `bare_game_path`). */
const GAME_PREFIX = /^\/[0-9a-f]{32}(?=\/)/;
const SHELL = /^\/(?:(?:(?:render|touch|icons)\/)?[\w-]+\.(?:html|js|css|png|webmanifest))?$/;

/** The address `url`'s file is stored under, or `null` to leave it alone. */
function keyFor(url) {
  const { origin, pathname, searchParams } = new URL(url);
  if (origin !== self.location.origin) return null;
  if ([...searchParams.keys()].some((name) => name !== "touch-ui")) return null;
  const path = pathname.replace(GAME_PREFIX, "");
  if (!SHELL.test(path)) return null;
  return origin + (path === "/index.html" ? "/" : path);
}

/** Stores a direct, successful answer: no redirect to the login page, no error,
 * and no HTML in place of another file. */
async function keep(key, response) {
  if (response.status !== 200 || response.redirected || response.type !== "basic") return;
  const html = (response.headers.get("Content-Type") || "").includes("text/html");
  if (html !== key.endsWith("/")) return;
  const cache = await caches.open(CACHE);
  await cache.put(key, response);
}

self.addEventListener("install", () => self.skipWaiting());

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const key = request.method === "GET" ? keyFor(request.url) : null;
  if (!key) return;
  // `no-cache`: the browser's own HTTP cache must not hide a new release
  const answer = fetch(request, { cache: "no-cache" });
  event.waitUntil(answer.then((response) => keep(key, response.clone())).catch(() => {}));
  event.respondWith(
    answer.catch(async () => (await (await caches.open(CACHE)).match(key)) || Response.error()),
  );
});

/** `ui/pwa.js` sends what the page loaded before this worker was there. */
self.addEventListener("message", (event) => {
  const keys = new Set((event.data?.keep || []).map(keyFor).filter(Boolean));
  const stored = [...keys].map(async (key) => {
    await keep(key, await fetch(key, { cache: "no-cache", redirect: "manual" }));
  });
  event.waitUntil(Promise.allSettled(stored));
});
