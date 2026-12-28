// The one place the browser talks to the game server. Moved out of `app.js`
// unchanged so the store, the pure view-model modules, and `app.js` itself
// all go through the same fetch wrapper.
//
// The gateway in front of this app does the login: a page load without a session
// is redirected there and back, while `/api/*` gets a plain 401. So a 401 here
// reloads the page. Handled once, for every caller.

/** Thrown instead of a plain `Error` when `api()` sees a 401, so a
 * caller that wants to tell "not signed in" apart from an ordinary refusal
 * can `instanceof` it. Nothing currently does; `goToLogin` has already fired
 * by the time this reaches a `catch`, so most callers just let it be one
 * more discarded rejection on the way to the browser leaving the page. */
export class AuthRequiredError extends Error {
  constructor(status) {
    super("not signed in");
    this.name = "AuthRequiredError";
    this.status = status;
  }
}

// Guards against the board poll (1.2s), the seat poll (5s) and a lobby
// refresh all hitting a 401 in the same tick and each trying to navigate -
// only the first should fire; a second `location.reload` while the first is
// still in flight is a wasted navigation at best.
let redirecting = false;

/** Reset the "already navigating to login" latch. Test-only - a real page
 * never needs this because a navigation away ends it anyway. */
export function resetAuthRedirect() {
  redirecting = false;
}

// When this tab last reloaded to sign in. A 401 that soon after means the page
// loads fine and the API still refuses, so another reload would only loop.
const RELOADED_KEY = "mcm-login-reload";
const RELOAD_GAP_MS = 60_000;

/** Reload the page so the gateway signs in again, at most once. No-op (returns
 * `false`) outside a browser - Node tests, or any non-browser import of this
 * module - rather than throwing on a missing `window`. */
export function goToLogin(win) {
  const w = win !== undefined ? win : typeof window === "undefined" ? undefined : window;
  if (!w || redirecting) return false;
  redirecting = true;
  if (Date.now() - Number(w.sessionStorage.getItem(RELOADED_KEY)) < RELOAD_GAP_MS) return false;
  w.sessionStorage.setItem(RELOADED_KEY, String(Date.now()));
  w.location.reload();
  return true;
}

export async function api(method, path, body) {
  const opts = { method, headers: {} };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(path, opts);
  // a 403 is signed in but not allowed: an ordinary refusal, below
  if (res.status === 401) {
    goToLogin();
    throw new AuthRequiredError(res.status);
  }
  let json;
  let parseFailed = false;
  try {
    json = await res.json();
  } catch {
    parseFailed = true;
  }
  if (!res.ok) {
    const detail = !parseFailed && json && json.detail !== undefined ? json.detail : `HTTP ${res.status}`;
    const message = Array.isArray(detail)
      ? detail.map((d) => `${(d.loc || []).join(".")}: ${d.msg}`).join("; ")
      : detail;
    const err = new Error(message);
    err.status = res.status;
    err.detail = !parseFailed ? json.detail : undefined;
    err.body = !parseFailed ? json : undefined;
    throw err;
  }
  // A 2xx whose body is not JSON (a same-origin HTML page, most likely a
  // login screen a redirect elsewhere hasn't caught) used to come back as a
  // `{detail: "HTTP 200: ..."}` sentinel handed to the caller as if it were
  // real data - `ui/render/board.js` then threw reaching into it for
  // `state.players`. Every current 2xx route in this api - GET, POST, and
  // every DELETE (`end_lobby_game`, `delete_game`) included - returns a real
  // JSON body, so there is no legitimate empty-body case to special-case
  // here; a caller that needs one should get `{}` from the endpoint, not a
  // silently-invented one here.
  if (parseFailed) {
    throw new Error(`HTTP ${res.status}: could not parse response`);
  }
  return json;
}

export function withUid(path, uid) {
  const sep = path.includes("?") ? "&" : "?";
  return `${path}${sep}uid=${encodeURIComponent(uid)}`;
}
