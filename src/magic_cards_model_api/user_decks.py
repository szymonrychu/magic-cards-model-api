"""Own decks per login, and the facts the lobby shows for them and the bundled decks.

A deck is saved whether or not it is legal. The table holds the text only: its
problems and facts are worked out on read, and cached. A game started from a
deck gets its own copy of the text, so a later edit or delete leaves it alone.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from datetime import datetime
from functools import lru_cache
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import AfterValidator, BaseModel, StringConstraints

from . import api_decks, oidc, scryfall
from .api_decks import DeckFacts, DeckValidation
from .decks import parse_decklist
from .play_records import SeatDeck, UserDeck
from .schemas import RequestModel
from .store import store

router = APIRouter(prefix="/api", tags=["decks"])

MAX_DECKS_PER_LOGIN = 100
MAX_TEXT_BYTES = 64 * 1024
MAX_NAME_LENGTH = 100
#: A legal 60+15 has at most 75. Each distinct name can cost a Scryfall request.
MAX_DISTINCT_CARDS = 250

_create_lock = threading.Lock()


def _storable(text: str) -> str:
    if "\x00" in text or len(text.encode()) > MAX_TEXT_BYTES:
        raise ValueError(f"a deck text is at most {MAX_TEXT_BYTES} bytes and holds no NUL")
    return text


DeckName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=MAX_NAME_LENGTH,
        pattern=r"\A[^\x00-\x1f\x7f]+\z",
    ),
]
DeckText = Annotated[str, StringConstraints(min_length=1), AfterValidator(_storable)]


class NewDeck(RequestModel):
    name: DeckName
    text: DeckText


class ChangedDeck(NewDeck):
    updated_at: datetime
    """The value the caller read; a deck saved since then is not overwritten."""


class CopyDeck(RequestModel):
    name: DeckName | None = None


class OwnDeck(DeckValidation, DeckFacts):
    id: str
    name: str
    text: str | None = None
    """Left out of the list."""
    created_at: datetime
    updated_at: datetime


class OwnDecksResponse(BaseModel):
    decks: list[OwnDeck]


class BundledDeckFacts(DeckFacts):
    file: str
    name: str


class BundledDeckFactsResponse(BaseModel):
    decks: list[BundledDeckFacts]


@lru_cache(maxsize=1024)
def fingerprint(text: str) -> str:
    """Equal for equal lists, however they are ordered, split or spelled."""
    try:
        boards: Any = [
            sorted(("/".join(scryfall.name_faces(name)), count) for count, name in board)
            for board in parse_decklist(text)
        ]
    except ValueError:
        boards = text.strip()
    return hashlib.sha256(json.dumps(boards).encode()).hexdigest()


def _hour() -> int:
    """A cache key that expires, so a Scryfall outage is not remembered for good."""
    return int(time.monotonic() // 3600)


@lru_cache(maxsize=1024)
def _report(text: str, name: str, hour: int) -> dict[str, Any]:
    """Problems and facts of one own deck. The result is shared: do not change it."""
    try:
        distinct = len({card for board in parse_decklist(text) for _, card in board})
    except ValueError:
        distinct = 0
    if distinct > MAX_DISTINCT_CARDS:
        message = f"{distinct} different cards, at most {MAX_DISTINCT_CARDS} are checked"
        return {"valid": False, "errors": [{"card": None, "message": message}], "warnings": []}
    check = api_decks.validate_decklist_text(text)
    unknown = frozenset(error["card"] for error in check["errors"] if error["card"])
    return {**check, **api_decks.deck_facts(text, name, unknown)}


def _bundled_name(text: str, file: str) -> str:
    return api_decks.deck_title(text) or file.removesuffix(".txt").replace("_", " ")


@lru_cache(maxsize=256)
def _bundled_facts(text: str, file: str, hour: int) -> dict[str, Any]:
    name = _bundled_name(text, file)
    return {"file": file, "name": name, **api_decks.deck_facts(text, name)}


def _bundled() -> list[tuple[str, str]]:
    """`(file name, text)` of every bundled deck."""
    files = api_decks.list_bundled_decks()["decks"]
    return [(file, (api_decks.DECKS_DIR / file).read_text()) for file in files]


def seat_deck(text: str, own: UserDeck | None = None) -> SeatDeck:
    """What a game keeps about one seat's deck: an own deck, else the bundled
    deck with the same list, else only the fingerprint."""
    mark = fingerprint(text)
    if own is not None:
        return SeatDeck(own.id, own.name, mark)
    for file, bundled in _bundled():
        if fingerprint(bundled) == mark:
            return SeatDeck(None, _bundled_name(bundled, file), mark)
    return SeatDeck(deck_fingerprint=mark)


def own_deck(request: Request, deck_id: str) -> UserDeck:
    """The caller's deck; 404 for no login, another login's deck and a deleted one."""
    deck = store.get_user_deck(oidc.require_sub(request), deck_id)
    if deck is None:
        raise KeyError("no such deck")
    return deck


def _answer(deck: UserDeck, *, with_text: bool = True) -> dict[str, Any]:
    answer = {
        **_report(deck.text, deck.name, _hour()),
        "id": deck.id,
        "name": deck.name,
        "created_at": deck.created_at,
        "updated_at": deck.updated_at,
    }
    if with_text:
        answer["text"] = deck.text
    return answer


def _create(sub: str, name: str, text: str) -> UserDeck:
    with _create_lock:
        if len(store.list_user_decks(sub)) >= MAX_DECKS_PER_LOGIN:
            raise HTTPException(
                status_code=409,
                detail=f"{MAX_DECKS_PER_LOGIN} decks are saved, delete one first",
            )
        return store.create_user_deck(sub, name=name, text=text, fingerprint=fingerprint(text))


@router.get("/deck-facts", response_model=BundledDeckFactsResponse)
def bundled_deck_facts() -> dict[str, Any]:
    hour = _hour()
    return {"decks": [_bundled_facts(text, file, hour) for file, text in _bundled()]}


@router.get("/me/decks", response_model=OwnDecksResponse, response_model_exclude_unset=True)
def list_own_decks(request: Request) -> dict[str, Any]:
    decks = store.list_user_decks(oidc.require_sub(request))
    return {"decks": [_answer(deck, with_text=False) for deck in decks]}


@router.post("/me/decks", response_model=OwnDeck, response_model_exclude_unset=True)
def create_own_deck(req: NewDeck, request: Request) -> dict[str, Any]:
    return _answer(_create(oidc.require_sub(request), req.name, req.text))


@router.get("/me/decks/{deck_id}", response_model=OwnDeck, response_model_exclude_unset=True)
def get_own_deck(deck_id: str, request: Request) -> dict[str, Any]:
    return _answer(own_deck(request, deck_id))


@router.put("/me/decks/{deck_id}", response_model=OwnDeck, response_model_exclude_unset=True)
def change_own_deck(deck_id: str, req: ChangedDeck, request: Request) -> dict[str, Any]:
    sub = own_deck(request, deck_id).sub
    changed = store.update_user_deck(
        sub,
        deck_id,
        name=req.name,
        text=req.text,
        fingerprint=fingerprint(req.text),
        expected_updated_at=req.updated_at,
    )
    if changed is None:
        own_deck(request, deck_id)
        raise HTTPException(
            status_code=409, detail="this deck was changed since you read it, open it again"
        )
    return _answer(changed)


@router.post("/me/decks/{deck_id}/copy", response_model=OwnDeck, response_model_exclude_unset=True)
def copy_own_deck(deck_id: str, req: CopyDeck, request: Request) -> dict[str, Any]:
    deck = own_deck(request, deck_id)
    name = req.name or f"{deck.name[: MAX_NAME_LENGTH - 5].rstrip()} copy"
    return _answer(_create(deck.sub, name, deck.text))


@router.delete("/me/decks/{deck_id}", status_code=204)
def delete_own_deck(deck_id: str, request: Request) -> None:
    if not store.delete_user_deck(oidc.require_sub(request), deck_id):
        raise KeyError("no such deck")
