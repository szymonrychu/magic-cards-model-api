"""The play page in headless Chrome as a phone or tablet: a real touch screen
to the page, and real touch events back.

A server hands out `ui/` as `app.py` does (also under `/<game id>/`), answers
the `/api/` reads from a prepared state and records every POST. Chrome is
driven over its debug port, so a tap lands on whatever is on top at that
point: a covered button fails the test.

Without Chrome the tests are skipped, but fail in CI.
"""

from __future__ import annotations

import functools
import json
import os
import subprocess
import threading
import time
import urllib.request
from collections.abc import Iterator
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
import websocket
from test_ui_viewport_layout import CHROME, UI, _crowded_state

GAME_ID = "0" * 32
GAME_PATH = f"/{GAME_ID}/"

_READS = {
    "/api/symbology": {"symbols": {}},
    "/api/decks": {"decks": []},
    "/api/lobby/games": {"games": []},
    "/api/lobby/seat-pairs": {"pairs": [], "sessions": False},
    f"/api/games/{GAME_ID}": _crowded_state(),
    f"/api/games/{GAME_ID}/log": {"log": [], "last_seq": 0},
}


class _Handler(SimpleHTTPRequestHandler):
    posts: list[tuple[str, Any]]

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-cache")  # as `app.py` sends `ui/`
        super().end_headers()

    def do_GET(self) -> None:  # noqa: N802 - the http.server hook name
        path = self.path.split("?", 1)[0]
        if path in _READS:
            body = json.dumps(_READS[path]).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path.startswith(GAME_PATH):
            self.path = path.removeprefix(GAME_PATH[:-1])
        super().do_GET()

    def do_POST(self) -> None:  # noqa: N802 - the http.server hook name
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.posts.append((self.path, json.loads(raw) if raw else None))
        self.send_error(404)

    def log_message(self, *args: object) -> None:
        pass


class TouchPage:
    def __init__(self, socket: websocket.WebSocket, origin: str, posts: list) -> None:
        self.socket = socket
        self.origin = origin
        self.posts = posts
        self.sent = 0
        self.touch: bool | None = None

    def command(self, method: str, **params: Any) -> dict[str, Any]:
        self.sent += 1
        self.socket.send(json.dumps({"id": self.sent, "method": method, "params": params}))
        while True:
            reply = json.loads(self.socket.recv())
            if reply.get("id") == self.sent:
                assert "error" not in reply, f"{method}: {reply['error']}"
                return reply["result"]

    def js(self, expression: str) -> Any:
        reply = self.command(
            "Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True
        )
        assert "exceptionDetails" not in reply, reply["exceptionDetails"]
        return reply["result"].get("value")

    def wait(self, expression: str, within: float = 30.0) -> None:
        deadline = time.monotonic() + within
        while True:
            try:
                if self.js(expression):
                    return
            except AssertionError:
                pass  # asked while a navigation was replacing the page
            assert time.monotonic() < deadline, f"never true within {within:g}s: {expression}"
            time.sleep(0.05)

    def screen(self, width: int, height: int, touch: bool = True) -> None:
        """A phone or tablet of this size; `touch=False` is a desktop window."""
        if touch != self.touch:
            # an open page would load again, over the next `open`
            self.command("Page.navigate", url="about:blank")
            self.touch = touch
        self.command(
            "Emulation.setDeviceMetricsOverride",
            width=width,
            height=height,
            deviceScaleFactor=1,
            mobile=touch,
        )
        self.command("Emulation.setTouchEmulationEnabled", enabled=touch)

    def open(self, path: str, ready: str = "#my-hand .card") -> None:
        """Load a game address as a browser that has never been here, and wait until
        `main()` has mounted the page."""
        self.command("Storage.clearDataForOrigin", origin=self.origin, storageTypes="local_storage")
        self.js("window.__old = true")
        self.command("Page.navigate", url=self.origin + path)
        self.wait(
            "!window.__old && document.readyState === 'complete'"
            f" && !!document.querySelector({json.dumps(ready)})"
        )

    def tap(self, selector: str) -> None:
        """One finger down and up in the middle of `selector`."""
        x, y = self.js(
            f"(() => {{ const r = document.querySelector({json.dumps(selector)})"
            ".getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()"
        )
        self.command("Input.dispatchTouchEvent", type="touchStart", touchPoints=[{"x": x, "y": y}])
        self.command("Input.dispatchTouchEvent", type="touchEnd", touchPoints=[])


def _debug_socket(profile: Path, within: float = 60.0) -> websocket.WebSocket:
    """Chrome picks a free debug port and writes it into its profile folder."""
    port_file = profile / "DevToolsActivePort"
    deadline = time.monotonic() + within
    while True:
        lines = port_file.read_text().split() if port_file.exists() else []
        if lines:
            try:
                url = f"http://127.0.0.1:{lines[0]}/json"
                with urllib.request.urlopen(url, timeout=5) as response:
                    pages = [t for t in json.load(response) if t["type"] == "page"]
            except OSError:
                pages = []  # not listening yet, or too slow to answer
            if pages:
                return websocket.create_connection(
                    pages[0]["webSocketDebuggerUrl"], suppress_origin=True, timeout=60
                )
        assert time.monotonic() < deadline, "Chrome never opened its debug port"
        time.sleep(0.1)


@pytest.fixture(scope="module")
def touch_page(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TouchPage]:
    if CHROME is None:
        (pytest.fail if os.environ.get("CI") else pytest.skip)("no Chrome or Chromium installed")
    handler = type("_TouchHandler", (_Handler,), {"posts": []})
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(handler, directory=str(UI)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    profile = tmp_path_factory.mktemp("chrome")
    chrome = subprocess.Popen(
        [
            str(CHROME),
            "--headless=new",
            "--disable-gpu",
            "--no-first-run",
            "--no-default-browser-check",
            f"--user-data-dir={profile}",
            "--remote-debugging-port=0",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        socket = _debug_socket(profile)
        try:
            yield TouchPage(socket, f"http://127.0.0.1:{server.server_address[1]}", handler.posts)
        finally:
            socket.close()
    finally:
        chrome.kill()
        chrome.wait()
        server.shutdown()
        server.server_close()
