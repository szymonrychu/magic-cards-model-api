"""Deck resolution and legality: the api side of the boundary.

2b's T5 (map Finding 1) moves this out of `decks_api.py`, where it used to
sit beside the lobby's UI-facing routes. Card-by-card resolution needs
`magic_cards_model.models.{Card, Deck, DeckIllegal}` (the engine) and
`scryfall.fetch_card`/`modern_status` (the 281-line Scryfall client and its
cache) - dependencies the lobby side of the eventual six-way cut must not
carry, because the Scryfall cache PVC is `ReadWriteOnce` and two Deployments
cannot share it. So these routes are mounted under plain `/api`, the same
namespace `app.py`'s engine-facing routes use, rather than under the lobby's
`/api/ui` - that split in the URL space is deliberate and already matches
where each side of the eventual cut will actually live.

`decks_api.start_game_from_decklists` (still lobby-owned) no longer imports
`validate_decklist_text` from here directly - it goes through
`api_client.ApiClient` instead, which today's `InProcessApiClient` still
implements by calling straight into this module, but which the cut can later
swap for an `httpx` call with no change to the caller.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from magic_cards_model.models import Card, Deck, DeckIllegal
from pydantic import BaseModel

from . import scryfall
from .decks import DecklistError, deck_support_warnings_from_cards, parse_decklist
from .schemas import DeckSupportWarning, DeckText, RequestModel

router = APIRouter(prefix="/api", tags=["decks"])


#: `decks/*.txt`, the same bundled decklists `serve.py --deck`/`--match` read
#: from, sitting at the repo root next to `pyproject.toml` (three parents up
#: from this file: `src/magic_cards_model_api/api_decks.py`). `DECKS_DIR` in
#: the environment points it at lists from outside the image.
DECKS_DIR = Path(os.environ.get("DECKS_DIR") or Path(__file__).resolve().parents[2] / "decks")


#: Main and side together. Checked before a card is looked up or a list expanded.
MAX_DECK_CARDS = 500


class BundledDecksResponse(BaseModel):
    decks: list[str]


class BundledDeckText(BaseModel):
    name: str
    text: str


class ValidateRequest(RequestModel):
    text: DeckText


class DeckProblem(BaseModel):
    card: str | None = None
    message: str


class DeckValidation(BaseModel):
    valid: bool
    errors: list[DeckProblem]
    warnings: list[DeckProblem]
    mainboard_size: int | None = None
    """Only present once the text parsed far enough to count cards - absent
    (not zero) on a syntax refusal, the same "key genuinely missing"
    distinction `response_model_exclude_unset=True` preserves on every route
    in this repo since T1."""
    sideboard_size: int | None = None
    support_warnings: list[DeckSupportWarning] = []
    """Flow 6 (W2): every distinct card this decklist names that the engine
    does not fully support (`decks.deck_support_warnings_from_cards`),
    worst status first - present once every name resolved to a real
    printing (mirrors `mainboard_size`'s own "far enough" rule), empty for a
    fully supported deck. Legality (`valid`/`errors`) is computed
    separately and never gated on this: a card the engine does not fully
    support can still be a perfectly legal, playable card."""


@router.get("/decks", response_model=BundledDecksResponse, response_model_exclude_unset=True)
def list_bundled_decks() -> dict[str, Any]:
    """The decklist files already in the repo, for a picker in the UI."""
    if not DECKS_DIR.is_dir():
        return {"decks": []}
    return {"decks": sorted(p.name for p in DECKS_DIR.glob("*.txt"))}


@router.get("/decks/{name}", response_model=BundledDeckText, response_model_exclude_unset=True)
def bundled_deck_text(name: str) -> dict[str, Any]:
    """One bundled decklist's raw text, so the UI can preview or edit it
    before starting a game. `name` must be a bare filename, since it comes off
    a URL path; a symlinked list (a mounted ConfigMap) is still served."""
    candidate = DECKS_DIR / name
    if Path(name).name != name or not candidate.is_file():
        raise KeyError(f"no bundled deck {name!r}")
    return {"name": name, "text": candidate.read_text()}


_ARCHETYPES = ("Aggro", "Control", "Combo", "Midrange", "Tempo", "Ramp")
_RARITIES = {"common": 0, "uncommon": 1, "rare": 2, "mythic": 3}


def deck_title(text: str) -> str | None:
    """`# Boros aggro - pilot ...`, the first line of a bundled deck file, as `Boros aggro`."""
    first = text.lstrip().split("\n", 1)[0].strip()
    if not first.startswith(("#", "//")):
        return None
    return first.lstrip("#/ ").split(" - ")[0].strip() or None


class DeckFacts(BaseModel):
    type: str | None = None
    colors: list[str] = []
    cover_card: str | None = None


def deck_facts(text: str, name: str = "", skip: frozenset[str] = frozenset()) -> dict[str, Any]:
    """Colours of the mainboard's nonland cards, the one of them to show on the deck
    (most copies, then rarest, then most expensive) and the archetype, only when
    the deck's name or title says it. `skip` names cards known not to resolve."""
    named = f"{deck_title(text) or ''} {name}".casefold().replace("_", " ").split()
    facts: dict[str, Any] = {
        "type": next((word for word in _ARCHETYPES if word.casefold() in named), None),
        "colors": [],
        "cover_card": None,
    }
    try:
        mainboard, _ = parse_decklist(text)
    except ValueError:
        return facts
    if sum(count for count, _ in mainboard) > MAX_DECK_CARDS:
        return facts
    colors: set[str] = set()
    best: tuple[int, int, float] = (0, 0, 0.0)
    for count, card in sorted(mainboard, key=lambda entry: entry[1]):
        if card in skip:
            continue
        try:
            raw = scryfall.fetch_card(card)
        except Exception:  # noqa: BLE001 - an unknown card is the deck check's to report
            continue
        front = (raw.get("card_faces") or [raw])[0]
        if "Land" in (front.get("type_line") or raw.get("type_line") or ""):
            continue
        colors.update(raw.get("colors", front.get("colors", [])))
        rank = (count, _RARITIES.get(raw.get("rarity", ""), 0), float(raw.get("cmc") or 0))
        if rank > best:
            best, facts["cover_card"] = rank, raw.get("name", card)
    facts["colors"] = [color for color in "WUBRG" if color in colors]
    return facts


def _resolve_all(names: list[str]) -> tuple[dict[str, Card], list[dict[str, Any]]]:
    """Every distinct card name resolved to a real Scryfall printing.

    Returns (resolved, errors) rather than raising on the first miss: a
    decklist with three typos should say all three, not just the first, the
    same "every problem, not just one" spirit `Deck.problems` already has.
    """
    resolved: dict[str, Card] = {}
    errors: list[dict[str, Any]] = []
    for name in names:
        if name in resolved:
            continue
        try:
            raw = scryfall.fetch_card(name)
            resolved[name] = Card.model_validate(raw)
        except Exception as exc:  # scryfall.ScryfallError, CardNotFound, ValidationError
            errors.append({"card": name, "message": str(exc)})
    return resolved, errors


def validate_decklist_text(text: str) -> dict[str, Any]:
    """The engine's own answer to "is this decklist legal", card-by-card.

    Shared by `POST /decks/validate` and `api_client.InProcessApiClient`
    (the latter is what `decks_api.start_game_from_decklists` calls, rather
    than importing this function - the former refuses to boot a game from an
    invalid list rather than let `load_deck_into_game` raise deep inside a
    request with no per-card detail).
    """
    try:
        mainboard, sideboard = parse_decklist(text)
    except DecklistError as exc:
        errors = [{"card": None, "message": problem} for problem in exc.problems]
        # the cards of the lines that can be read are checked too, within the same limit
        if exc.count <= MAX_DECK_CARDS:
            errors += _resolve_all(exc.names)[1]
        return {"valid": False, "errors": errors, "warnings": []}

    if sum(count for count, _ in [*mainboard, *sideboard]) > MAX_DECK_CARDS:
        message = f"more than {MAX_DECK_CARDS} cards, the most a deck may hold here"
        return {"valid": False, "errors": [{"card": None, "message": message}], "warnings": []}

    names = [name for _, name in [*mainboard, *sideboard]]
    resolved, errors = _resolve_all(names)
    mainboard_size = sum(count for count, _ in mainboard)
    sideboard_size = sum(count for count, _ in sideboard)

    if errors:
        return {
            "valid": False,
            "errors": errors,
            "warnings": [],
            "mainboard_size": mainboard_size,
            "sideboard_size": sideboard_size,
        }

    # Flow 6 (W2): every card resolved to a real printing, so it is
    # classifiable regardless of whether the deck goes on to be legal -
    # support and legality are two separate questions about the same cards.
    support_warnings = deck_support_warnings_from_cards(resolved)

    deck = Deck(
        name="validate",
        mainboard={name: count for count, name in mainboard},
        sideboard={name: count for count, name in sideboard},
    )
    warnings = [
        {"card": name, "message": f"{name} is {status} in Modern"}
        for name in resolved
        if (status := scryfall.modern_status(scryfall.fetch_card(name))) != "legal"
    ]
    try:
        deck.check_legality(lambda name: resolved[name])
    except DeckIllegal as exc:
        return {
            "valid": False,
            "errors": [{"card": None, "message": problem} for problem in exc.problems],
            "warnings": warnings,
            "mainboard_size": mainboard_size,
            "sideboard_size": sideboard_size,
            "support_warnings": support_warnings,
        }
    return {
        "valid": True,
        "errors": [],
        "warnings": warnings,
        "mainboard_size": mainboard_size,
        "sideboard_size": sideboard_size,
        "support_warnings": support_warnings,
    }


@router.post("/decks/validate", response_model=DeckValidation, response_model_exclude_unset=True)
def validate_decklist(req: ValidateRequest) -> dict[str, Any]:
    return validate_decklist_text(req.text)
