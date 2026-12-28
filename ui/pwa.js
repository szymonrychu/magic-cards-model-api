// The installable app, touch screens only: registers `sw.js` and says in the
// lobby when there is no connection.

/** How often a lost connection is asked about again. */
const RETRY_MS = 3000;

/** Whether the server answers. `navigator.onLine` alone stays true on a network
 * that leads nowhere. Any answer counts, a redirect to the login included. */
async function reachable(win) {
  if (!win.navigator.onLine) return false;
  try {
    await win.fetch("/config.json", { method: "HEAD", cache: "no-store", redirect: "manual" });
    return true;
  } catch {
    return false;
  }
}

/** "No connection" above Start, which is off until the server answers again. */
function watchConnection(doc, win) {
  const start = doc.querySelector("#start-game");
  const note = doc.createElement("div");
  note.id = "offline-note";
  note.className = "error";
  note.setAttribute("role", "status");
  note.textContent = "No connection";
  note.hidden = true;
  start.before(note);
  let retry = null;
  const check = async () => {
    clearTimeout(retry);
    const up = await reachable(win);
    const back = up && !note.hidden;
    note.hidden = up;
    start.disabled = !up;
    if (!up) retry = setTimeout(check, RETRY_MS);
    // a lobby that opened without its deck list loads again
    const decks = doc.querySelector("#you-bundled");
    if (back && !doc.querySelector("#lobby").hidden && decks.options.length < 2) win.location.reload();
  };
  win.addEventListener("online", check);
  win.addEventListener("offline", check);
  check();
}

/** Registers the worker, then hands it the files this page has loaded, so there
 * is no list of files to maintain. */
async function register(win) {
  const workers = win.navigator.serviceWorker;
  if (!workers) return;
  await workers.register("/sw.js");
  const { active } = await workers.ready;
  if (win.document.readyState !== "complete") {
    await new Promise((done) => win.addEventListener("load", done, { once: true }));
  }
  // a page the worker already answers has had its files stored on the way
  if (workers.controller) return;
  const loaded = win.performance.getEntriesByType("resource").map((entry) => entry.name);
  active.postMessage({ keep: [win.location.href, ...loaded] });
}

export function mountPwa(doc) {
  const win = doc.defaultView;
  watchConnection(doc, win);
  register(win).catch((e) => console.error(`could not install the app: ${e.message}`));
}
