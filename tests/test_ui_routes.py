"""Where the play UI is served: `/`, with `/play/` redirecting to it.

The UI used to be mounted at `/play`, out of the way of the sibling
`magic-cards-model-test-frontend` repo's mount at `/`. It is the front door of
this deployment, so it moved to `/`, the sibling frontend moved to `/frontend`,
and `/play/` redirects rather than 404s - the people most likely to ask for it
are the ones who had it bookmarked.

The half of this file that does not depend on the move is the more important
half: a StaticFiles mount at `/` matches every otherwise-unclaimed path, and
mount order is the only thing keeping it from shadowing the whole API. Those
tests pass with or without the move, and they are what would catch it if a
later edit registered the mount too early.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from magic_cards_model_api import page_serving

#: The tiny page tests/conftest.py builds for this process.
PAGE = page_serving.chosen_dir(os.environ)
PUBLIC = Path(__file__).resolve().parents[1] / "web" / "public"
ASSET = "assets/app-test.js"


@pytest.fixture(autouse=True, scope="module")
def page_files() -> Iterator[None]:
    """What a build puts beside the page: the real `web/public` and one asset."""
    before = set(PAGE.iterdir())
    shutil.copytree(PUBLIC, PAGE, dirs_exist_ok=True)
    (PAGE / "assets").mkdir(exist_ok=True)
    (PAGE / ASSET).write_text("startGame")
    yield
    for added in set(PAGE.iterdir()) - before:
        shutil.rmtree(added) if added.is_dir() else added.unlink()


def _is_the_page(text: str) -> bool:
    return text == (PAGE / "index.html").read_text()


def test_the_root_serves_the_lobby(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200, response.text
    assert _is_the_page(response.text)


def test_the_relative_assets_resolve_from_the_root(client: TestClient) -> None:
    for name in ("sw.js", "manifest.webmanifest", ASSET):
        response = client.get(f"/{name}")
        assert response.status_code == 200, name
        assert response.content == (PAGE / name).read_bytes(), name


def test_a_new_release_is_not_hidden_by_a_stored_file(client: TestClient) -> None:
    game = "0" * 32
    for path in ("/", "/sw.js", f"/{game}/", f"/{game}/sw.js"):
        first = client.get(path)
        assert first.headers["cache-control"] == "no-cache", path
        again = client.get(path, headers={"If-None-Match": first.headers["etag"]})
        assert again.status_code == 304, path


def test_play_redirects_to_the_root(client: TestClient) -> None:
    for path in ("/play", "/play/"):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 307, (path, response.status_code)
        assert response.headers["location"] == "/"


def test_a_bookmarked_asset_under_play_redirects_to_its_new_place(client: TestClient) -> None:
    response = client.get("/play/sw.js", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/sw.js"


def test_following_the_redirect_lands_on_the_lobby(client: TestClient) -> None:
    response = client.get("/play/", follow_redirects=True)
    assert response.status_code == 200
    assert _is_the_page(response.text)


def test_a_game_is_served_at_its_own_bare_uuid_path(client: TestClient, game: str) -> None:
    """T7: the owner's own ask - `https://<base>/<game uuid>` - is now the
    canonical address, served the same page `/g/<uuid>/` always was."""
    response = client.get(f"/{game}/")
    assert response.status_code == 200, response.text
    assert _is_the_page(response.text)
    assert response.text == client.get("/").text


def test_a_bare_uuid_with_no_slash_redirects_to_the_trailing_slash(
    client: TestClient, game: str
) -> None:
    """`document.baseURI` resolution depends on the trailing slash - without
    it, a relative `sw.js` would drop the game id segment entirely and
    request `/sw.js` instead of `/<id>/sw.js`."""
    response = client.get(f"/{game}", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == f"/{game}/"


def test_assets_under_the_bare_uuid_path_resolve_to_the_real_files(
    client: TestClient, game: str
) -> None:
    """The page's relative links resolve, once served from `/<id>/`, to
    requests under that same prefix - and those must answer with the real
    file, not another copy of the page."""
    for name in ("sw.js", "manifest.webmanifest", ASSET):
        response = client.get(f"/{game}/{name}")
        assert response.status_code == 200, name
        assert response.content == (PAGE / name).read_bytes(), name


def test_an_unmatched_subpath_under_the_bare_uuid_still_falls_back_to_the_page(
    client: TestClient, game: str
) -> None:
    response = client.get(f"/{game}/no-such-asset")
    assert response.status_code == 200
    assert _is_the_page(response.text)


def test_a_bare_uuid_path_does_not_escape_the_ui_directory(client: TestClient, game: str) -> None:
    """`rest` is attacker-controlled - `../../pyproject.toml` must not read a
    file outside the page's directory. Percent-encoded (`%2e%2e`) so the request actually
    reaches this route's own handler instead of being dot-segment-normalised
    away by the test client before it is sent - a plain `../../../` in the
    literal URL never even reaches this route (it resolves client-side to
    `/pyproject.toml`, a 404 through the ordinary root mount, which proves
    nothing about this route's own traversal guard). Falls back to the page
    like any other unmatched subpath, rather than 404ing or serving the
    escaped file."""
    response = client.get(f"/{game}/%2e%2e/%2e%2e/%2e%2e/pyproject.toml")
    assert response.status_code == 200
    assert _is_the_page(response.text)
    assert "requires-python" not in response.text


def test_a_malformed_game_id_is_not_treated_as_a_game(client: TestClient) -> None:
    """The disambiguation rule, tested directly: a game id is exactly 32
    lowercase hex characters (`uuid4().hex` - `repository.py`), not "any
    single path segment". Anything shy of that must fall through to the
    ordinary static mount (and 404 there) rather than being swallowed by the
    game route - the actual hazard a bare `/<something>/` creates at the
    root, now resolved at routing time by a dedicated path convertor rather
    than by accident."""
    too_short = "a" * 31
    too_long = "a" * 33
    uppercase = "A" * 32
    non_hex = "g" * 32  # "g" is not a hex digit
    for candidate in (too_short, too_long, uppercase, non_hex):
        response = client.get(f"/{candidate}/")
        assert response.status_code == 404, (candidate, response.status_code)


def test_root_static_assets_are_not_swallowed_by_the_game_route(client: TestClient) -> None:
    """The other half of the same guarantee: every asset the lobby root
    serves must keep answering as itself, never as a fallback to
    `index.html` because some route upstream mistook its name for a game
    id."""
    for name in ("sw.js", ASSET):
        assert client.get(f"/{name}").content == (PAGE / name).read_bytes(), name


def test_the_g_path_redirects_to_the_bare_canonical_form(client: TestClient, game: str) -> None:
    """T7: `/g/<uuid>/` is kept working, but only as a redirect - the bare
    path is canonical now (it is the literal shape the owner asked to be
    redirected to on Start), and the owner's own two-tabs use case only
    works cleanly off one canonical address per game."""
    response = client.get(f"/g/{game}/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == f"/{game}/"


def test_a_bare_g_path_redirects_to_the_bare_canonical_form_in_one_hop(
    client: TestClient, game: str
) -> None:
    """`/g/<uuid>` (no trailing slash) used to redirect to `/g/<uuid>/` and
    stop there. Now that `/g/<uuid>/` is itself only a redirect, this jumps
    straight to the real canonical address instead of bouncing through the
    now-vestigial slashed `/g/` form first."""
    response = client.get(f"/g/{game}", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == f"/{game}/"


def test_assets_under_the_g_path_still_resolve_once_the_redirect_is_followed(
    client: TestClient, game: str
) -> None:
    """A bookmarked `/g/<id>/sw.js` must keep landing on the real file, not on
    the page - `TestClient` follows redirects by default, so this is the
    end-to-end guarantee bookmarks and existing links get."""
    for name in ("sw.js", "manifest.webmanifest", ASSET):
        response = client.get(f"/g/{game}/{name}")
        assert response.status_code == 200, name
        assert response.content == (PAGE / name).read_bytes(), name


def test_an_unmatched_subpath_under_the_g_path_still_falls_back_to_the_page(
    client: TestClient, game: str
) -> None:
    response = client.get(f"/g/{game}/no-such-asset")
    assert response.status_code == 200
    assert _is_the_page(response.text)


def test_a_g_path_does_not_escape_the_ui_directory(client: TestClient, game: str) -> None:
    """The same traversal guard, exercised through the compatibility
    redirect: a `%2e%2e` escape must never survive into the `Location`
    header (which would just re-pose the same attack one hop later against
    the browser's own dot-segment resolution) - it collapses to the game's
    own root instead, exactly like an unmatched subpath does."""
    response = client.get(f"/g/{game}/%2e%2e/%2e%2e/%2e%2e/pyproject.toml", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == f"/{game}/"
    followed = client.get(f"/g/{game}/%2e%2e/%2e%2e/%2e%2e/pyproject.toml")
    assert followed.status_code == 200
    assert _is_the_page(followed.text)
    assert "requires-python" not in followed.text


def test_the_api_is_not_shadowed_by_the_root_mount(client: TestClient) -> None:
    """The guard. A catch-all mount at `/` registered before these routes
    would answer them - with 404s, since it has no such files - and every
    seat, every agent and the browser itself would lose the API at once."""
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/games").status_code == 200
    assert client.get("/api/lobby/games").status_code == 200
    assert client.get("/api/decks").status_code == 200
    assert client.get("/api/card-names").status_code == 200


def test_the_openapi_surface_still_answers(client: TestClient) -> None:
    assert client.get("/openapi.json").status_code == 200
    assert client.get("/docs").status_code == 200


def test_an_unknown_path_is_still_a_404(client: TestClient) -> None:
    """`html=True` on the mount serves `index.html` for a directory, not for
    every miss: a typo must not come back as a cheerful 200."""
    assert client.get("/no-such-page.html").status_code == 404


# -- the home-screen app: manifest and icons ----------------------------------

GAME_HEX = "0123456789abcdef0123456789abcdef"
MANIFEST_PATHS = ("/manifest.webmanifest", f"/{GAME_HEX}/manifest.webmanifest")


def _png_size(body: bytes) -> tuple[int, int]:
    """Width and height from a PNG's IHDR chunk, which must come first."""
    assert body[:8] == b"\x89PNG\r\n\x1a\n", body[:8]
    assert body[12:16] == b"IHDR", body[12:16]
    return int.from_bytes(body[16:20], "big"), int.from_bytes(body[20:24], "big")


def test_the_manifest_is_served_as_a_manifest_from_the_lobby_and_a_game(
    client: TestClient,
) -> None:
    for path in MANIFEST_PATHS:
        response = client.get(path)
        assert response.status_code == 200, (path, response.status_code)
        content_type = response.headers["content-type"].split(";")[0].strip()
        assert content_type == "application/manifest+json", (path, content_type)
        manifest = response.json()
        assert manifest["name"] and manifest["short_name"], manifest
        assert manifest["display"] == "fullscreen"
        assert manifest["orientation"] == "any"
        # Relative: installed from `/<game id>/` it reopens that game, from
        # `/` the lobby - both inside the `/` scope.
        assert manifest["start_url"] == "./"
        assert manifest["scope"] == "/"
        assert manifest["background_color"] == "#10131a"
        assert manifest["theme_color"] == "#10131a"
        icons = {icon["sizes"]: icon for icon in manifest["icons"]}
        assert set(icons) == {"192x192", "512x512"}, icons
        for size, icon in icons.items():
            assert icon["type"] == "image/png"
            assert icon["src"] == f"icons/icon-{size.split('x')[0]}.png"


def test_the_manifest_start_url_resolves_to_the_page_it_was_installed_from(
    client: TestClient,
) -> None:
    from urllib.parse import urljoin

    for path, page in zip(MANIFEST_PATHS, ("/", f"/{GAME_HEX}/"), strict=True):
        manifest = client.get(path).json()
        assert urljoin(f"https://host{path}", manifest["start_url"]) == f"https://host{page}"


def test_the_app_icons_are_pngs_of_their_declared_size(client: TestClient) -> None:
    for prefix in ("", f"/{GAME_HEX}"):
        for size in (192, 512):
            response = client.get(f"{prefix}/icons/icon-{size}.png")
            assert response.status_code == 200, (prefix, size, response.status_code)
            assert response.headers["content-type"] == "image/png"
            assert _png_size(response.content) == (size, size)
