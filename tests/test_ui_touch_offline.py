"""The installable app on a touch screen: it opens without a connection, stores
only the page's own files, and is not there for anyone else."""

from __future__ import annotations

import functools
import os
import shutil
import threading
import time
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import NamedTuple

import pytest
from test_ui_viewport_layout import UI
from touch_page import GAME_PATH, TouchPage, _Handler, touch_page  # noqa: F401 - a fixture

LOBBY = "/?touch-ui=1"

_STORED = (
    "caches.open('mcm-shell').then((c) => c.keys())"
    ".then((keys) => keys.map((r) => new URL(r.url).pathname))"
)
#: the start page and every script and style this page loaded are stored
_ALL_STORED = (
    f"{_STORED}.then((paths) => paths.includes('/') && performance"
    ".getEntriesByType('resource')"
    ".map((e) => new URL(e.name).pathname.replace(/^\\/[0-9a-f]{32}(?=\\/)/, ''))"
    ".filter((p) => /[.](js|css)$/.test(p)).every((p) => paths.includes(p)))"
)
_REGISTRATIONS = "navigator.serviceWorker.getRegistrations().then((all) => all.length)"
_NOTE = "document.querySelector('#offline-note')"
_START_OFF = "document.querySelector('#start-game').disabled"


class Site(NamedTuple):
    page: TouchPage
    files: Path
    handler: type


@pytest.fixture
def site(touch_page: TouchPage, tmp_path: Path) -> Iterator[Site]:  # noqa: F811
    """A server of its own for each test, so a new origin with no worker yet,
    over a copy of `ui/` that the test may change."""
    files = tmp_path / "ui"
    shutil.copytree(UI, files)

    class Handler(_Handler):
        posts: list = []
        down = False
        redirected: tuple[str, ...] = ()
        redirect_to = "/index.html"

        def handle_one_request(self) -> None:
            if type(self).down:
                self.close_connection = True  # no answer at all
                return
            super().handle_one_request()

        def do_GET(self) -> None:  # noqa: N802 - the http.server hook name
            if self.path in self.redirected:
                self.send_response(302)
                self.send_header("Location", self.redirect_to)
                self.end_headers()
                return
            super().do_GET()

    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(files)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    before = touch_page.origin
    touch_page.origin = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        yield Site(touch_page, files, Handler)
    finally:
        touch_page.origin = before
        server.shutdown()
        server.server_close()


def _install(page: TouchPage, path: str = LOBBY) -> None:
    page.screen(390, 844)
    page.open(path, ready="#more-toggle")
    page.wait(_ALL_STORED)


def _reload(page: TouchPage) -> None:
    page.js("window.__old = true")
    page.command("Page.reload")
    page.wait("!window.__old && !!document.querySelector('#more-toggle')")


def test_without_a_connection_the_lobby_opens_and_start_is_off(site: Site) -> None:
    _install(site.page)
    assert not site.page.js(_START_OFF)
    site.handler.down = True
    _reload(site.page)
    site.page.wait(f"!{_NOTE}.hidden && {_START_OFF}")
    assert site.page.js("document.querySelector('#lobby').getBoundingClientRect().height > 0")
    site.handler.down = False
    site.page.wait(f"!!{_NOTE} && {_NOTE}.hidden && !{_START_OFF}")


def test_a_game_address_stores_only_the_root_files(site: Site) -> None:
    _install(site.page, f"{GAME_PATH}?touch-ui=1")
    _reload(site.page)
    stored = site.page.js(_STORED)
    assert not [p for p in stored if p.startswith(("/api/", GAME_PATH)) or p == "/config.json"]


def test_a_redirect_is_never_stored(site: Site) -> None:
    site.handler.redirected = ("/icons/icon-192.png",)
    _install(site.page)
    _reload(site.page)  # only now does the worker see this page's requests
    assert site.page.js("!!navigator.serviceWorker.controller")
    assert site.page.js("fetch('/icons/icon-192.png').then((r) => r.redirected)")
    time.sleep(1)  # storing runs after the answer
    assert "/icons/icon-192.png" not in site.page.js(_STORED)


def test_a_login_redirect_reaches_the_browser_and_keeps_the_stored_page(site: Site) -> None:
    signin = site.files / "signin"  # a folder the worker leaves alone
    signin.mkdir()
    (signin / "login.html").write_text('<!doctype html><p id="signin">Sign in</p>')
    _install(site.page)
    _reload(site.page)
    assert site.page.js("!!navigator.serviceWorker.controller")
    site.handler.redirect_to = "/signin/login.html"
    site.handler.redirected = (LOBBY,)
    site.page.command("Page.reload")
    site.page.wait(
        "location.pathname === '/signin/login.html' && !!document.querySelector('#signin')"
    )
    time.sleep(1)  # storing runs after the answer
    stored = site.page.js(
        "caches.open('mcm-shell').then((c) => c.match('/')).then((r) => r.text())"
    )
    assert 'id="lobby"' in stored


def test_a_changed_file_is_used_at_the_next_load(site: Site) -> None:
    _install(site.page)
    _reload(site.page)
    app = site.files / "app.js"
    app.write_text(app.read_text() + "\nwindow.__release = 2;\n")
    later = time.time() + 10
    os.utime(app, (later, later))
    _reload(site.page)
    assert site.page.js("window.__release") == 2


@pytest.mark.parametrize(("path", "touch"), [("/", True), (LOBBY, False)])
def test_nothing_is_registered_without_the_touch_layout(site: Site, path: str, touch: bool) -> None:
    site.page.screen(844, 390, touch=touch)
    site.page.open(path, ready="#you-bundled")
    time.sleep(1)  # `main()` mounts after its first reads
    assert site.page.js(_REGISTRATIONS) == 0
    assert not site.page.js(f"!!{_NOTE}")
