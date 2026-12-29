// The service worker, for the whole site: the network first, the stored copy
// only without a connection. It handles the page and its static files alone,
// never `/api/`, `/config.json`, the login, or a query that may hold a seat id.

const CACHE = "mcm-web";
/** `/<game id>/x` is the same file as `/x` (`app.py`'s `bare_game_path`). */
const GAME_PREFIX = /^\/[0-9a-f]{32}(?=\/)/;
/** Every address the server answers with the one page. */
const PAGE = /^\/(?:index\.html|[0-9a-f]{32}(?:\/(?:(?:replay|match)\/?)?)?|history(?:\/statistics)?\/?)?$/;
const FILE = /^\/(?:(?:assets|icons)\/)?[\w.-]+\.(?:js|css|png|svg|woff2|webmanifest)$/;

/** The address `url`'s file is stored under, or `null` to leave it alone. */
function keyFor(url) {
  const { origin, pathname, search } = new URL(url);
  if (origin !== self.location.origin || search) return null;
  if (PAGE.test(pathname)) return `${origin}/`;
  const path = pathname.replace(GAME_PREFIX, "");
  return FILE.test(path) ? origin + path : null;
}

/** Stores a direct, successful answer: no redirect to the login page, no error,
 * and no HTML in place of another file. A new page drops the assets it no
 * longer names. */
async function keep(key, response) {
  if (response.status !== 200 || response.redirected || response.type !== "basic") return false;
  const html = (response.headers.get("Content-Type") || "").includes("text/html");
  if (html !== key.endsWith("/")) return false;
  const text = html ? await response.clone().text() : null;
  const cache = await caches.open(CACHE);
  await cache.put(key, response);
  if (text !== null) {
    for (const stored of await cache.keys()) {
      const { pathname } = new URL(stored.url);
      if (pathname.startsWith("/assets/") && !text.includes(pathname)) await cache.delete(stored);
    }
  }
  return true;
}

async function fetchAndKeep(key) {
  const response = await fetch(key, { cache: "no-cache", redirect: "manual" });
  const copy = response.clone();
  return (await keep(key, response)) ? copy : null;
}

/** The page and what it names, so that one visit is enough to open it offline. */
async function fill() {
  const page = await fetchAndKeep(`${self.location.origin}/`);
  if (!page) return;
  const named = [...(await page.text()).matchAll(/(?:href|src)="([^"]+)"/g)];
  const keys = named.map(([, path]) => keyFor(new URL(path, `${self.location.origin}/`))).filter(Boolean);
  await Promise.allSettled(keys.map(fetchAndKeep));
}

self.addEventListener("install", (event) => {
  self.skipWaiting();
  event.waitUntil(fill().catch(() => {}));
});

/** Also clears what the old page's worker had stored. */
self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((names) => Promise.all(names.filter((name) => name !== CACHE).map((name) => caches.delete(name)))),
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  const key = request.method === "GET" ? keyFor(request.url) : null;
  if (!key) return;
  // `no-cache`: the browser's own HTTP cache must not hide a new release.
  // A file under `assets/` has its release in its name.
  const answer = fetch(request, key.includes("/assets/") ? {} : { cache: "no-cache" });
  event.waitUntil(answer.then((response) => keep(key, response.clone())).catch(() => {}));
  event.respondWith(
    answer.catch(async () => (await (await caches.open(CACHE)).match(key)) || Response.error()),
  );
});
