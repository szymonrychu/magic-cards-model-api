"""Where the built page (`web/`) is, and how it is served."""

from __future__ import annotations

import os
import re
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath
from typing import Any

REPO = Path(__file__).resolve().parents[2]


def chosen_dir(env: Mapping[str, str], repo: Path = REPO) -> Path:
    """`MCM_WEB_DIST`, default `web/dist`. The directory need not be there yet."""
    return Path(env.get("MCM_WEB_DIST") or repo / "web" / "dist")


def page_dir(env: Mapping[str, str], repo: Path = REPO) -> Path:
    """The chosen directory, which must hold a built page."""
    chosen = chosen_dir(env, repo)
    if not (chosen / "index.html").is_file():
        raise RuntimeError(f"{chosen} is not built, run `mise run web:build` or set MCM_WEB_DIST")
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
    """The id the web build wrote into its page."""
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
