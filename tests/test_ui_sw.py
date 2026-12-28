"""`ui/sw.js` under Node, with a fake worker scope: what is stored, and that the
stored copy is only for when there is no connection."""

from __future__ import annotations

from ui_node import UI, requires_node, run_module

pytestmark = requires_node

SITE = "https://play.example"
GAME = f"{SITE}/{'0' * 32}"

#: Loads the worker; `ask(url)` is one GET: what the page got, or `null` when the
#: worker left the request to the browser. `server` is what the network answers,
#: `null` for no connection.
_WORKER = """
const { readFileSync } = process.getBuiltinModule("node:fs");
const stored = new Map();
const listeners = {};
let server = { status: 200, type: "basic", redirected: false, html: false, body: "new" };
const reply = (r) => ({
  ...r,
  headers: { get: () => (r.html ? "text/html; charset=utf-8" : "text/javascript") },
  clone: () => reply(r),
});
const caches = {
  open: async () => ({ put: async (k, v) => stored.set(k, v), match: async (k) => stored.get(k) }),
};
const fetch = async () => {
  if (!server) throw new TypeError("offline");
  return reply(server);
};
const self = {
  location: { origin: site },
  addEventListener: (name, f) => (listeners[name] = f),
};
new Function("self", "caches", "fetch", "Response", readFileSync(source, "utf8"))(
  self, caches, fetch, { error: () => ({ body: "error" }) },
);
const ask = async (url, method = "GET") => {
  let answer = null;
  const waits = [];
  const respondWith = (p) => (answer = p);
  listeners.fetch({ request: { url, method }, respondWith, waitUntil: (p) => waits.push(p) });
  const got = await answer;
  await Promise.all(waits);
  return got && got.body;
};
"""


def _run(body: str, result: str) -> list:
    """Runs `body` against a fresh worker and answers `result`."""
    script = f"{_WORKER}(async () => {{ {body}; return {result}; }})()"
    return run_module("touch.js", script, source=str(UI / "sw.js"), site=SITE, game=GAME)


def test_api_config_login_and_queries_are_left_alone() -> None:
    urls = [
        f"{SITE}/api/games/1?uid=secret",
        f"{SITE}/api/symbol-svg",
        f"{SITE}/config.json",
        f"{SITE}/oauth2/start",
        f"{SITE}/app.js?uid=secret",
        f"{GAME}/?touch-ui=1&token=secret",
        f"{SITE}/sim/x.js",
        "https://elsewhere.example/app.js",
    ]
    answers, post, keys = _run(
        f"const answers = []; for (const u of {urls}) answers.push(await ask(u));"
        " const post = await ask(`${site}/app.js`, 'POST')",
        "[answers, post, [...stored.keys()]]",
    )
    assert answers == [None] * len(urls)
    assert post is None
    assert keys == []


def test_a_game_address_stores_the_files_of_the_root() -> None:
    keys = _run(
        "server.html = true; await ask(`${game}/?touch-ui=1`); await ask(`${site}/index.html`);"
        " server.html = false; await ask(`${game}/render/board.js`)",
        "[...stored.keys()]",
    )
    assert keys == [f"{SITE}/", f"{SITE}/render/board.js"]


def test_redirects_errors_and_login_pages_are_not_stored() -> None:
    keys = _run(
        "const good = server;"
        " for (const bad of [{ status: 302 }, { status: 0, type: 'opaqueredirect' },"
        " { redirected: true }, { status: 403 }, { status: 500 }, { html: true }]) {"
        " server = { ...good, ...bad }; await ask(`${site}/app.js`); }"
        " server = good; await ask(`${site}/`)",
        "[...stored.keys()]",
    )
    assert keys == []


def test_the_network_comes_first_and_the_copy_only_without_it() -> None:
    result = _run(
        "const url = `${site}/app.js`; server.body = 'old'; const first = await ask(url);"
        " server.body = 'new'; const second = await ask(url);"
        " server.status = 500; const failing = await ask(url);"
        " server = null",
        "[first, second, failing, await ask(url), await ask(`${site}/no.js`)]",
    )
    assert result == ["old", "new", "new", "new", "error"]


def test_the_list_the_page_sends_follows_the_same_rules() -> None:
    keys = _run(
        "const waits = []; listeners.message({ data: { keep: [`${site}/app.js`,"
        " `${game}/app.js`, `${site}/api/decks`, `${site}/x.js?uid=1`] },"
        " waitUntil: (p) => waits.push(p) }); await Promise.all(waits)",
        "[...stored.keys()]",
    )
    assert keys == [f"{SITE}/app.js"]
