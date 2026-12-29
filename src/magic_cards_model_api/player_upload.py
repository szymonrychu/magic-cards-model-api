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

from . import guides, player_document, seat_brief, visibility
from .seat_thoughts import CREDENTIAL
from .sim.redact import REDACTED
from .store import store

logger = logging.getLogger(__name__)

KEPT_FOR = timedelta(days=90)
#: A Session found this long after its game's last move belongs to an old game, one from before
#: the uploads were switched on.
_OLD_GAME = timedelta(hours=1)
_DOCUMENTS = "/api/v1/collections/docs/documents"
_HEADING = re.compile(r"^(#{2,6}) (.*)$", re.MULTILINE)
#: The heading of a report on one game, by its id or its wording.
_GAME_REPORT = re.compile(
    r"\b(?=[0-9a-f]*\d)[0-9a-f]{8}(?:[0-9a-f]{24})?\b|^(?:seat report|play review|game\b)"
    r"|\bgame of \d{4}-|\bseen from\b|\bacross the table\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Settings:
    url: str
    tenant: str
    token_url: str
    client_id: str
    client_secret: str

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Settings | None:
        """`None`, so no uploads, unless every variable is set."""
        names = ("URL", "TENANT", "TOKEN_URL", "CLIENT_ID", "CLIENT_SECRET")
        values = [(env.get(f"PLAYER_RAG_{name}") or "").strip() for name in names]
        return cls(*values) if all(values) else None

    def __repr__(self) -> str:  # the secret must not reach a log or a traceback
        return f"Settings({self.url}, {self.tenant})"


def expect(game_id: str, player: str, last_move: float) -> None:
    """Note that `player`'s document is due, for a game that one is kept of."""
    archived = store.archived(game_id)
    if archived is None or datetime.now(UTC).timestamp() - last_move > _OLD_GAME.total_seconds():
        return
    if archived.owner_user_id == visibility.SIM_OWNER and not (
        archived.game and archived.game.is_over
    ):
        return  # a match that was cancelled or broke off
    kind = player_document.kind_of(archived, player)
    path = player_document.path(game_id, player)
    if kind and path:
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
        headers = {
            "Authorization": f"Bearer {self._token()}",
            "X-Any-Rag-Tenant": self._settings.tenant,
        }
        for row in due:
            try:
                if row["stored_at"] < old:
                    self._delete(row, headers)
                elif not self._reviews_pending(row["game_id"]):
                    self._upload(row, headers)
            except player_document.StillRunning:
                continue
            except player_document.Refused:
                logger.warning("game document refused (%s)", row["path"])
                store.delete_player_document(row["path"])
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

    def _upload(self, row: Mapping[str, Any], headers: Mapping[str, str]) -> None:
        text = player_document.build(row["game_id"], row["player"], row["kind"])
        if text is None:
            store.delete_player_document(row["path"])
            return
        # any-rag gives a `meta` part to the file before it, so the order counts.
        parts: list[tuple[str, Any]] = [
            ("file", (row["path"], text.encode(), "text/markdown")),
            ("meta", (None, "kind=game")),
            ("meta", (None, f"game_kind={row['kind']}")),
        ]
        decklist = store.decklists(row["game_id"]).get(row["player"])
        if decklist and (notes := deck_notes(decklist)):
            parts.append(("file", (notes[0], notes[1].encode(), "text/markdown")))
            parts.append(("meta", (None, "kind=notes")))
        url = self._settings.url.rstrip("/") + _DOCUMENTS
        self._http.post(url, files=parts, headers=headers).raise_for_status()
        store.player_document_uploaded(row["path"])
        logger.info("game document uploaded (%s)", row["path"])

    def _delete(self, row: Mapping[str, Any], headers: Mapping[str, str]) -> None:
        if row["uploaded"]:
            url = f"{self._settings.url.rstrip('/')}{_DOCUMENTS}/{row['path']}"
            answer = self._http.delete(url, headers=headers)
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
