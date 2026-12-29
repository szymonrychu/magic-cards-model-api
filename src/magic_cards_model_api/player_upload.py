"""Uploads the game documents of AI players and their decks' notes to any-rag.

A row of `player_documents` is the whole state: it is written when a seat's Session stops,
marked once any-rag has taken the document, and deleted with the document after
`KEPT_FOR`. A failed upload or deletion is tried again on the next pass.
"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from . import audit, guides, player_document, review, seat_brief
from .seat_thoughts import CREDENTIAL
from .sim.redact import REDACTED
from .store import store

logger = logging.getLogger(__name__)

KEPT_FOR = timedelta(days=90)
_DOCUMENTS = "/api/v1/collections/docs/documents"
_HEADING = re.compile(r"^(#{2,6}) (.*)$", re.MULTILINE)
#: The heading of a report on one game, by its id or its wording.
_GAME_REPORT = re.compile(
    r"\bgame (?:of\b|(?=\d*[a-f])[0-9a-f]{8}(?:[0-9a-f]{24})?\b)"
    r"|^(?:seat report|play review)|\bseen from\b|\bacross the table\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Settings:
    url: str
    tenant: str
    token_url: str
    client_id: str
    client_secret: str
    #: Games that ended before this get no document.
    since: datetime

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Settings | None:
        """`None`, so no uploads, unless every variable is set and `SINCE` is an RFC3339 time."""
        names = ("URL", "TENANT", "TOKEN_URL", "CLIENT_ID", "CLIENT_SECRET")
        values = [(env.get(f"PLAYER_RAG_{name}") or "").strip() for name in names]
        try:
            since = datetime.fromisoformat((env.get("PLAYER_RAG_SINCE") or "").strip())
        except ValueError:
            since = None
        if all(values) and since and since.tzinfo:
            return cls(*values, since)
        if values[0]:  # the chart sets these only with `playerDocuments` enabled
            logger.warning(
                "game documents are not uploaded: PLAYER_RAG_SINCE is empty or not an RFC3339 "
                "time with a zone, or another PLAYER_RAG_ variable is empty"
            )
        return None

    def __repr__(self) -> str:  # the secret must not reach a log or a traceback
        return f"Settings({self.url}, {self.tenant})"


def expect(game_id: str, player: str, since: datetime) -> None:
    """Note that `player`'s document is due, for a game that one is kept of."""
    archived = store.archived(game_id)
    if archived is None or not (kind := player_document.kind_of(archived, player)):
        return
    ending = review.ending_of(audit.entries(game_id))
    if player_document.broken_off(archived, ending):
        return
    over = ending or (archived.game and archived.game.is_over)
    # No row of the end: the game ended before the ledger recorded ends.
    if over and (not ending or datetime.fromisoformat(ending["ts"]) < since):
        return
    if path := player_document.path(game_id, player):
        store.save_player_document(path, game_id, player, kind)


def without_game_reports(notes: str) -> str:
    """Deck notes less each section, with its subsections, that reports on one game."""
    kept, start, dropped = [], 0, 0  # `dropped` is the level of the section being left out
    for heading in _HEADING.finditer(notes):
        if not dropped:
            kept.append(notes[start : heading.start()])
        start, level = heading.start(), len(heading[1])
        if not dropped or level <= dropped:
            dropped = level if _GAME_REPORT.search(heading[2]) else 0
    if not dropped:
        kept.append(notes[start:])
    return CREDENTIAL.sub(REDACTED, "".join(kept))


def deck_notes(decklist: str) -> tuple[str, str] | None:
    """Path and text of the notes on the deck this list is, if the guides hold any."""
    library = guides.GuideLibrary(seat_brief.decks_root())
    found = library.identify(guides.parse_decklist(decklist))
    if found.confidence != guides.CONFIDENT or found.guide is None:
        return None
    file = found.guide.root / "NOTES.md"
    if not file.is_file():
        return None
    text = without_game_reports(file.read_text(encoding="utf-8"))
    return (f"notes/{found.guide.slug}.md", text) if text.strip() else None


class Uploader:
    def __init__(
        self,
        settings: Settings,
        reviews_pending: Callable[[str], bool],
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._reviews_pending = reviews_pending
        self._http = httpx.Client(timeout=60.0, transport=transport)

    def sweep(self) -> None:
        old = datetime.now(UTC) - KEPT_FOR
        due = [r for r in store.player_documents() if r["stored_at"] < old or not r["uploaded"]]
        if not due:
            return
        headers: dict[str, str] = {}  # filled before the first request
        for row in due:
            try:
                if row["stored_at"] < old:
                    self._delete(row, headers)
                elif not self._reviews_pending(row["game_id"]):
                    self._upload(row, headers)
            except player_document.StillRunning:
                continue
            except Exception as exc:  # noqa: BLE001 - the type only: a message may quote the text
                logger.warning("game document %s not done (%s)", row["path"], _reason(exc))

    def _token(self) -> str:
        s = self._settings
        answer = self._http.post(
            s.token_url,
            data={"grant_type": "client_credentials"},
            auth=(s.client_id, s.client_secret),
        )
        answer.raise_for_status()
        return answer.json()["access_token"]

    def _request(
        self, method: str, path: str, headers: dict[str, str], **kwargs: Any
    ) -> httpx.Response:
        if not headers:
            headers["Authorization"] = f"Bearer {self._token()}"
            headers["X-Any-Rag-Tenant"] = self._settings.tenant
        url = self._settings.url.rstrip("/") + _DOCUMENTS + path
        return self._http.request(method, url, headers=headers, **kwargs)

    def _upload(self, row: Mapping[str, Any], headers: dict[str, str]) -> None:
        try:
            text = player_document.build(row["game_id"], row["player"], row["kind"])
        except player_document.Refused:
            logger.warning("game document refused (%s)", row["path"])
            text = None
        if text is None:
            self._delete(row, headers)
            return
        # any-rag gives a `meta` part to the file before it, so the order counts.
        parts: list[tuple[str, Any]] = [
            ("file", (row["path"], text.encode(), "text/markdown")),
            ("meta", (None, "kind=game")),
            ("meta", (None, f"game_kind={row['kind']}")),
        ]
        try:
            decklist = store.decklists(row["game_id"]).get(row["player"])
            if decklist and (notes := deck_notes(decklist)):
                parts.append(("file", (notes[0], notes[1].encode(), "text/markdown")))
                parts.append(("meta", (None, "kind=notes")))
        except Exception as exc:  # noqa: BLE001 - the type only: a message may quote the notes
            logger.warning("deck notes not uploaded (%s)", type(exc).__name__)
        self._request("POST", "", headers, files=parts).raise_for_status()
        store.player_document_uploaded(row["path"])
        logger.info("game document uploaded (%s)", row["path"])

    def _delete(self, row: Mapping[str, Any], headers: dict[str, str]) -> None:
        # Also for a row not marked uploaded: any-rag may hold an earlier or unmarked upload.
        answer = self._request("DELETE", f"/{row['path']}", headers)
        if answer.status_code != 404:
            answer.raise_for_status()
        store.delete_player_document(row["path"])


def _reason(exc: Exception) -> str:
    status = f" {exc.response.status_code}" if isinstance(exc, httpx.HTTPStatusError) else ""
    return type(exc).__name__ + status


def run(closing: threading.Event, uploader: Uploader | None, interval: float = 60.0) -> None:
    """Until `closing`. Stored thinking goes after `KEPT_FOR` even with uploads off."""
    # The first pass comes after the seat monitor has found the reviews a restart left running.
    while not closing.wait(interval):
        try:
            store.delete_seat_thoughts_before(datetime.now(UTC) - KEPT_FOR)
            if uploader is not None:
                uploader.sweep()
        except Exception as exc:  # noqa: BLE001 - tried again on the next pass
            logger.warning("game document pass failed (%s)", _reason(exc))
