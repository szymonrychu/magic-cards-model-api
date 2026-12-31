"""Which revision of the deck-guides corpus this process is playing against.

The guides are a third repository (`github.com/szymonrychu/mtg-decks`). A copy
of it says which revision it is in one of two ways: a `GUIDES_REVISION_FILE`
stamp beside the files, or a real `.git`.

The `.git` half is read by hand rather than by shelling out to `git`: the
checkout may belong to another uid, so `git rev-parse` there refuses on
`safe.directory` before it prints anything. Reading `HEAD` (and `packed-refs`,
and the `gitdir:` file a linked worktree has instead of a directory) is the
whole of what `rev-parse HEAD` does for this case anyway.

This is a stamp, not a pin.
"""

from __future__ import annotations

import re
from pathlib import Path

#: The stamp of the checked-out revision, relative to the guides root.
GUIDES_REVISION_FILE = ".guides-revision"

#: What the briefing and the plan-file header say when neither mechanism left
#: a revision behind - guides copied into place by hand, say. Never an
#: exception: a missing revision costs a game its provenance, not its seat.
UNKNOWN_REVISION = "unknown"

_SHA = re.compile(r"^[0-9a-f]{7,40}$")


def guides_revision(root: Path | str) -> str:
    """The corpus revision under `root`, or `UNKNOWN_REVISION`."""
    root = Path(root)
    return _from_stamp(root) or _from_git(root) or UNKNOWN_REVISION


def _read(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def _from_stamp(root: Path) -> str:
    return _read(root / GUIDES_REVISION_FILE)


def _git_dir(root: Path) -> Path | None:
    """`root/.git`, following the `gitdir: <path>` file a linked worktree has
    in place of a directory."""
    dot_git = root / ".git"
    if dot_git.is_dir():
        return dot_git
    pointer = _read(dot_git)
    if not pointer.startswith("gitdir:"):
        return None
    target = Path(pointer[len("gitdir:") :].strip())
    if not target.is_absolute():
        target = root / target
    return target if target.is_dir() else None


def _from_git(root: Path) -> str:
    git_dir = _git_dir(root)
    if git_dir is None:
        return ""
    head = _read(git_dir / "HEAD")
    if not head.startswith("ref:"):
        return head if _SHA.match(head) else ""
    ref = head[len("ref:") :].strip()
    return _loose_ref(git_dir, ref) or _packed_ref(git_dir, ref)


def _loose_ref(git_dir: Path, ref: str) -> str:
    value = _read(git_dir / ref)
    return value if _SHA.match(value) else ""


def _packed_ref(git_dir: Path, ref: str) -> str:
    """`git pack-refs` (and every fresh clone) moves refs out of their own
    files into one `packed-refs` list; a checkout that has been packed is the
    ordinary case, not an exotic one."""
    for line in _read(git_dir / "packed-refs").splitlines():
        if line.startswith(("#", "^")):
            continue
        sha, _, name = line.partition(" ")
        if name.strip() == ref and _SHA.match(sha):
            return sha
    return ""
