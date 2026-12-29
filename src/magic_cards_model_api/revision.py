"""A per-game change counter, so a poll of an unchanged board is answered
without building one.

Every repository method that can change what a state view shows bumps it,
`locked()` included (the setup routes and the pregame edit the live `Game` in
place under that lock). The count is process-local; the tag therefore also
carries what another process's write moves in the shared store.
"""

from __future__ import annotations

import functools
import secrets
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from hashlib import sha256
from typing import Any

_BOOT = secrets.token_hex(8)
_revisions: dict[str, int] = {}
_lock = threading.Lock()


def bump(game_id: str) -> None:
    with _lock:
        _revisions[game_id] = _revisions.get(game_id, 0) + 1


def current(game_id: str) -> int:
    with _lock:
        return _revisions.get(game_id, 0)


def changes_game(method: Callable[..., Any]) -> Callable[..., Any]:
    """For a repository method taking the game id first."""

    @functools.wraps(method)
    def wrapper(repository: Any, game_id: str, *args: Any, **kwargs: Any) -> Any:
        try:
            return method(repository, game_id, *args, **kwargs)
        finally:
            bump(game_id)

    return wrapper


def holds_game(
    locked: Callable[[Any, str], Iterator[Any]],
) -> Callable[[Any, str], Any]:
    """`locked()` as a context manager that bumps when it lets go."""
    enter = contextmanager(locked)

    @functools.wraps(locked)
    @contextmanager
    def wrapper(repository: Any, game_id: str) -> Iterator[Any]:
        with enter(repository, game_id) as game:
            try:
                yield game
            finally:
                bump(game_id)

    return wrapper


def etag(repository: Any, game_id: str, viewer: object, included: set[str]) -> str:
    """The validator of one viewer's state view. Read it before building the
    view, so a change made during the build is seen by the next poll."""
    with _lock:
        revision = _revisions.get(game_id, 0)
    parts = (
        _BOOT,
        game_id,
        revision,
        repository.max_record_seq(game_id),
        repository.pause_generation(game_id),
        repository.live_position(game_id),
        viewer,
        sorted(included),
    )
    return f'"{sha256(repr(parts).encode()).hexdigest()[:32]}"'
