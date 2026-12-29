"""Which page the server serves (`ui/` or the built `web/`), and how."""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path, PurePosixPath

REPO = Path(__file__).resolve().parents[2]


def page_dir(env: Mapping[str, str], repo: Path = REPO) -> Path:
    """`MCM_UI`: `web` (default), which must have been built, or `ui`."""
    choice = env.get("MCM_UI") or "web"
    if choice == "ui":
        return repo / "ui"
    if choice != "web":
        raise RuntimeError(f"MCM_UI must be 'ui' or 'web', got {choice!r}")
    built = repo / "web" / "dist"
    if not (built / "index.html").is_file():
        raise RuntimeError(f"{built} is not built, run `mise run web:build` or set MCM_UI=ui")
    return built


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
