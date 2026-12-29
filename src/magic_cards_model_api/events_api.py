"""The event stream of one game, read by the page with `fetch`."""

from __future__ import annotations

import asyncio
import json
import signal
import threading
import time
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from . import game_access, revision, visibility
from .play_records import GameEvent
from .schemas import GameEventView
from .store import store

router = APIRouter(
    prefix="/api/games/{game_id}", tags=["events"], route_class=game_access.GameAccessRoute
)

TICK_SECONDS = 0.25
#: A blank line this often keeps proxies from closing an idle stream.
KEEPALIVE_SECONDS = 15.0
#: The page reconnects from its last number, so a forgotten stream does not live for ever.
LIFETIME_SECONDS = 900.0
_BATCH = 500

_stopping = False


def _watch_stop_signals() -> None:
    """End the open streams as soon as the server is told to stop. The server waits for
    them before it runs any shutdown hook, so the signal itself is the only early word."""
    for number in (signal.SIGTERM, signal.SIGINT):
        previous = signal.getsignal(number)
        if not callable(previous):
            continue

        def stop(signum: int, frame: Any, previous: Callable[..., Any] = previous) -> None:
            global _stopping
            _stopping = True
            previous(signum, frame)

        signal.signal(number, stop)


def lifespan(
    inner: Callable[[Any], AbstractAsyncContextManager[None]],
) -> Callable[[Any], AbstractAsyncContextManager[None]]:
    """`inner`'s lifespan, with the stop signals watched: started under the server's own
    handlers, which are chained."""

    @asynccontextmanager
    async def run(app: Any) -> AsyncIterator[None]:
        global _stopping
        _stopping = False
        if threading.current_thread() is threading.main_thread():
            _watch_stop_signals()
        async with inner(app):
            yield

    return run


def _line(event: GameEvent, viewer: visibility.Viewer) -> str:
    body = {
        "number": event.number,
        "ledger": event.ledger_seq,
        **visibility.redact_event(event.payload, viewer),
    }
    return json.dumps(body, separators=(",", ":")) + "\n"


async def _stream(
    game_id: str, viewer: visibility.Viewer, after: int, follow: bool
) -> AsyncIterator[str]:
    """Waiting holds no thread and no database connection: it watches the game's change
    counter, and reads the store only when that moved or a keep-alive is due."""
    seen = None
    started = sent = time.monotonic()
    read = 0.0
    while not _stopping and time.monotonic() - started < LIFETIME_SECONDS:
        # Before the read: a change made during it is picked up next round.
        number = revision.current(game_id)
        now = time.monotonic()
        if number != seen or now - read >= KEEPALIVE_SECONDS:
            rows = await run_in_threadpool(store.events_since, game_id, after, _BATCH)
            read = now
            if rows:
                after = rows[-1].number
                sent = now
                yield "".join(_line(row, viewer) for row in rows)
            if len(rows) == _BATCH:
                continue
            seen = number
            if not follow or await run_in_threadpool(store.admin_key, game_id) is None:
                return
        if now - sent >= KEEPALIVE_SECONDS:
            sent = now
            yield "\n"
        await asyncio.sleep(TICK_SECONDS)


@router.get(
    "/events",
    responses={
        200: {"model": GameEventView, "description": "A stream of these, one JSON object per line"}
    },
)
async def get_events(
    game_id: str, uid: str | None = None, after: int = Query(0, ge=0), follow: bool = True
) -> StreamingResponse:
    """The game's events numbered above `after`, one JSON object per line, then every new
    one as it is stored; `follow=false` ends after the stored ones. Cut to what `uid`
    could see when each happened (`visibility.redact_event`)."""
    if await run_in_threadpool(store.admin_key, game_id) is None:
        raise KeyError(f"no game {game_id}")
    viewer = await run_in_threadpool(visibility.resolve_viewer, game_id, uid)
    return StreamingResponse(
        _stream(game_id, viewer, after, follow),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "private, no-cache", "X-Accel-Buffering": "no"},
    )
