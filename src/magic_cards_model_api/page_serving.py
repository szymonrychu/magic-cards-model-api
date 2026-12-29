"""Which page the server serves (`ui/` or the built `web/`), and how."""

from __future__ import annotations

import os
import re
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath
from typing import Any

REPO = Path(__file__).resolve().parents[2]


def chosen_dir(env: Mapping[str, str], repo: Path = REPO) -> Path:
    """`MCM_UI`: `web` (default) or `ui`. The directory need not be there yet."""
    choice = env.get("MCM_UI") or "web"
    if choice == "ui":
        return repo / "ui"
    if choice != "web":
        raise RuntimeError(f"MCM_UI must be 'ui' or 'web', got {choice!r}")
    return repo / "web" / "dist"


def page_dir(env: Mapping[str, str], repo: Path = REPO) -> Path:
    """The chosen directory; `web` must have been built."""
    chosen = chosen_dir(env, repo)
    if chosen == repo / "web" / "dist" and not (chosen / "index.html").is_file():
        raise RuntimeError(f"{chosen} is not built, run `mise run web:build` or set MCM_UI=ui")
    return chosen


def lifespan(
    inner: Callable[[Any], Any], env: Mapping[str, str] = os.environ, repo: Path = REPO
) -> Callable[[Any], Any]:
    """A server does not start without its page. Importing the app needs none."""

    @asynccontextmanager
    async def run(app: Any) -> AsyncIterator[Any]:
        page_dir(env, repo)
        async with inner(app) as state:
            yield state

    return run


def build_id(directory: Path) -> str | None:
    """The id the web build wrote into its page. The old UI has none."""
    index = directory / "index.html"
    if not index.is_file():
        return None
    found = re.search(r'<meta name="build-id" content="([^"]+)"', index.read_text())
    return found.group(1) if found else None


def cache_control(path: Path, directory: Path) -> str:
    """Files under `assets/` carry a content hash in their name; all else is re-asked."""
    if path.resolve().is_relative_to(directory.resolve() / "assets"):
        return "public, max-age=31536000, immutable"
    return "no-cache"


def names_a_file(rest: str) -> bool:
    """A missing one of these is a 404, never the page."""
    path = PurePosixPath(rest)
    return bool(path.suffix) or path.parts[:1] == ("assets",)
