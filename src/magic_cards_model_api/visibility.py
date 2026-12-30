"""One place that decides what a caller may see: hidden-information filtering.

Every endpoint that can return a card identity resolves the caller's `uid`
through `resolve_viewer` and passes the result through `redact_view` (state)
or `redact_log_entry` (the audit log) before it leaves the process. This is
the server-side replacement for what used to be a client-side filter in
mcp.py - the client only ever saw the *correct* answer here because it chose
to compute it; anything that talked to the API directly got the full state.
Now the server is the only place the rule lives.

`resolve_viewer` answers one of three ways:

- a player's username - the seat this uid opens, or, for an advisor uid
  (`repository.Advisor`), the human seat that advisor watches. Its own hand
  is visible, the opponent's is not, and neither library nor sideboard is -
  not even the viewer's own, matching the real game (nobody reads their own
  library). **An advisor resolving to a username, rather than to a fourth
  kind of viewer, is the whole design**: every function below then filters
  for the human without knowing an advisor exists, so an advisor's view is
  byte-identical to its human's by construction rather than by two code
  paths agreeing. What an advisor may *do* is a different question, and one
  this module never asks - `game_access.py` answers it.

  **This function is for visibility only.** Nothing that decides *who is
  acting* may call it, precisely because of the resolution above: an
  advisor uid resolves to its human here, so "does this uid open the seat
  this request names" comes back `True` for a credential whose entire
  point is that it may not act. `app.decide`, `app._answer_declaration`
  and `app._pregame_seat` each asked it that question and each therefore
  waved an advisor through, leaving `game_access.py`'s gate as the only
  thing refusing. They call `game_access.seat_for_uid` now - the
  authorization twin, which never resolves an advisor - and that is what
  makes the sentence above ("one this module never asks") true rather than
  merely intended.
- `ADMIN` - the game's admin key (store.py), minted once at creation and
  handed only to whoever created the game. Full visibility, no redaction -
  the operator's own eye, the same trust level `audit.snapshot` already
  grants the log by design.
- `None` - no uid, an unknown one, or one minted for a different game. Sees
  nothing hidden. A caller that presents nothing must never see more than
  one that presents garbage, and neither may see more than one that presents
  someone else's seat.
"""

from __future__ import annotations

import re
from typing import Any
from uuid import UUID

from .audit import ADVICE_ACTION, PLAN_ACTION, SCRIPT_RUN_ACTIONS
from .store import player_for_advisor_uid, store


class _Admin:
    def __repr__(self) -> str:  # pragma: no cover - debugging aid only
        return "ADMIN"


ADMIN = _Admin()

Viewer = str | _Admin | None


def resolve_viewer(game_id: str, uid: str | None) -> Viewer:
    """What `uid` may see in `game_id`: see the module docstring."""
    if not uid:
        return None
    if store.is_admin(game_id, uid):
        return ADMIN
    player = store.player_for_uid(game_id, uid)
    if player is not None:
        return player
    return player_for_advisor_uid(game_id, uid)


#: The owner of a simulator match's game (`sim/claude.py`): its seat tools tell a live seat
#: nothing about the other one beyond the table.
SIM_OWNER = "sim:claude"
#: Simulator matches started with `counts_for_scores`, by game id (in memory, as the matches are).
SCORED_GAMES: set[str] = set()


def takes_reflection(game_id: str, owner: str | None) -> bool:
    """A simulator match takes a look back only when it counts for scores."""
    return owner != SIM_OWNER or game_id in SCORED_GAMES


#: Detail keys of the other seat's row that a blind game keeps, and the card references among them.
_BLIND_KEYS = frozenset(
    {"player", "players", "allowed", "accepted", "outcome", "take", "winner", "drawn"}
)
_BLIND_REFS = frozenset({"card", "targets", "attackers", "blocks"})
#: Rows whose detail is the seat's own business: only that they happened is shown.
_BLIND_OPAQUE = frozenset(
    {"decide", "report_problem", "ai_seat", "pregame_stalled", PLAN_ACTION, ADVICE_ACTION}
)
_HIDDEN = "<hidden>"


def redact_blind_log_entry(entry: dict[str, Any], viewer: Viewer) -> dict[str, Any] | None:
    """`redact_log_entry` for a live simulator match, where the reader chose both decklists:
    a refused attempt, a free text or an unrevealed card name of the other seat, and the seed,
    each give its hand or library away."""
    redacted = redact_log_entry(entry, viewer)
    if redacted is None or viewer is ADMIN:
        return redacted
    detail = {k: v for k, v in (redacted.get("detail") or {}).items() if k != "seed"}
    if viewer is None or detail.get("player") != viewer:
        if detail.get("allowed") is False or detail.get("accepted") is False:
            return None
        if redacted.get("action") in _BLIND_OPAQUE:
            detail = {k: v for k, v in detail.items() if k == "player"}
        else:
            public = public_names(entry.get("snapshot") or {})
            detail = {
                k: _public_refs(v, public) if k in _BLIND_REFS else v
                for k, v in detail.items()
                if k in _BLIND_KEYS or k in _BLIND_REFS
            }
    return {**redacted, "detail": detail}


def public_names(snapshot: dict[str, Any]) -> str:
    """Everything a snapshot shows the whole table, as one text to search."""
    snapshot = redact_snapshot(snapshot, "")
    words = [*(snapshot.get("life") or {}), *(snapshot.get("battlefield") or [])]
    words += [name for names in (snapshot.get("graveyards") or {}).values() for name in names]
    words += list(snapshot.get("exile") or [])
    words += [str(item.get("name")) for item in snapshot.get("stack") or []]
    return "\n".join(words).casefold()


def _public_refs(value: Any, public: str) -> Any:
    """Card references of the other seat: ids are opaque, a name stays only when on the table."""
    if isinstance(value, list):
        return [_public_refs(item, public) for item in value]
    if isinstance(value, dict):
        return {key: _public_refs(item, public) for key, item in value.items()}
    if not isinstance(value, str):
        return value
    try:
        UUID(value)
    except ValueError:
        faces = [face.casefold() for face in value.split(" // ")]
        return value if any(face in public for face in faces) else _HIDDEN
    return value


def _blind_prompt(
    pending: dict[str, Any], view: dict[str, Any], viewer: Viewer, seen: frozenset[str]
) -> dict[str, Any]:
    """A simulator seat learns that the other one is deciding, not the question: some name a
    card the table has not seen."""
    player = pending.get("player")
    if player == viewer or player in seen:
        return pending
    if store.owner_user_id(str(view.get("game_id"))) != SIM_OWNER:
        return pending
    return {**pending, "prompt": f"{player} is deciding"}


def redact_view(view: dict[str, Any], viewer: Viewer) -> dict[str, Any]:
    """A full state view, as `viewer` may see it.

    Counts are untouched - `hand_count`, `library_count`, etc. live on each
    player's own block, not here, so they stay visible however this comes
    out. Card identities are what this function guards: the opponent's hand,
    the contents and order of every library and sideboard, and - new here -
    the candidate cards of a pending decision that is not this viewer's own.
    A graveyard or exile card's own identity stays public either way (CR
    400.2) - what is trimmed for a card that is not the viewer's own is just
    its `cast_options` affordance (`_redact_cast_options`), the same
    "own block only" treatment `_redact_player` already gives `decklist`.

    A *hand* card now carries `cast_options` too (evoke and the rest of the
    CR 118.9 keywords that are cast from hand - `serialize._cast_options_of`),
    and it needs no `_redact_cast_options` pass of its own: `hands` below
    replaces every list that is not the viewer's own with `[]`, card, field
    and all. CR 402.3 - "a player can't look at the cards in another player's
    hand" - is answered by dropping the card, which is strictly more than
    dropping one of its keys, and a viewer with no uid at all matches no
    player name and so reads every hand empty.
    """
    if viewer is ADMIN:
        return view
    # Built from the *unredacted* view, before `libraries`/`sideboards` are
    # popped below, so `redact_pending_decision` can still hand the deciding
    # player the identity of the exact cards their own pending decision names
    # (CR 701.20e: a look is shown to the specified player) even though those
    # zones are about to disappear from the response entirely. Every card on
    # the board is indexed, not just the viewer's - a decision can only ever
    # name cards from the deciding player's own zone, so looking up an
    # opponent's card here is never reachable, but building the map without
    # first guessing whose cards matter is simpler than trying to scope it.
    has_pending = view.get("pending_decision") is not None
    seen = seen_by(view, viewer)
    if "stack" in view:
        # Before the card lookup, which hands stack entries to a decision.
        view = {**view, "stack": [_redact_moved(entry, viewer, seen) for entry in view["stack"]]}
    card_lookup = _card_lookup(view) if has_pending else None
    hidden_ids = _hidden_card_ids(view, viewer) if has_pending else None
    view = dict(view)
    view["hands"] = {
        name: (cards if name in seen else []) for name, cards in view.get("hands", {}).items()
    }
    view["players"] = [_redact_player(player, viewer) for player in view.get("players", [])]
    if view.get("pregame") is not None:
        view["pregame"] = redact_pregame(view["pregame"], viewer)
    if "exile" in view:
        view["exile"] = [
            _redact_cast_options(_redact_facedown_card(card, viewer, seen), viewer, seen)
            for card in view["exile"]
        ]
    if "exile_pile" in view:
        view["exile_pile"] = [
            _redact_cast_options(_redact_facedown_card(card, viewer, seen), viewer, seen)
            for card in view["exile_pile"]
        ]
    if "graveyards" in view:
        view["graveyards"] = {
            player: [_redact_cast_options(card, viewer, seen) for card in cards]
            for player, cards in view["graveyards"].items()
        }
    if "play_permissions" in view:
        view["play_permissions"] = {
            player: [_redact_permission(entry, viewer, seen) for entry in entries]
            for player, entries in view["play_permissions"].items()
        }
    for zone_key in ("battlefield", "stack", "phased_out"):
        if zone_key in view:
            view[zone_key] = [
                _redact_facedown_object(card, viewer, seen) for card in view[zone_key]
            ]
    view.pop("libraries", None)
    view.pop("sideboards", None)
    if "known_cards" in view:
        view["known_cards"] = _redact_known_cards(view["known_cards"], viewer, seen)
    if "hand_known_to_opponents" in view:
        marked = view.pop("hand_known_to_opponents")
        if isinstance(marked, dict):
            own = {
                name: [card for card in ids if isinstance(card, str)]
                for name, ids in marked.items()
                if name in seen and isinstance(ids, list)
            }
            if own:
                view["hand_known_to_opponents"] = own
    for contents_key in _CONTENTS_KEYS:
        if contents_key in view:
            view[contents_key] = _own_entry_only(view[contents_key], viewer)
    if "undo" in view and (own := _own_entry_only(view.pop("undo"), viewer)):
        view["undo"] = own
    if view.get("pending_decision") is not None:
        view["pending_decision"] = redact_pending_decision(
            view["pending_decision"], viewer, card_lookup, hidden_ids, seen=seen
        )
        view["pending_decision"] = _blind_prompt(view["pending_decision"], view, viewer, seen)
    if viewer is not None:
        view["you"] = viewer
        view["deciding_for"] = sorted(seen - {viewer})
    return view


def seen_by(view: dict[str, Any], viewer: Viewer) -> frozenset[str]:
    """The players whose in-game information `viewer` sees as its own.

    Itself, and - CR 723.4 - every player it is controlling right now: "If
    information about an object in the game would be visible to the player
    being controlled, it's visible to both that player and the controller of
    the player." Read off the unredacted view's own `player_control`
    (`serialize.state_view`), so the rule rides with the board it describes.

    Only objects *in the game*. The same rule's second sentence keeps "cards
    outside the game" with the controlled player alone, which is why nothing
    here widens a sideboard, a decklist, or a `sideboard_contents` block:
    those stay own-entry-only, keyed on `viewer` and never on this set."""
    if not isinstance(viewer, str):
        return frozenset()
    control = view.get("player_control") or {}
    return frozenset({viewer} | {player for player, who in control.items() if who == viewer})


#: The own-only, unordered zone summaries `serialize.state_view` adds on
#: request (`include_contents`), each shaped `{username: [{card, count}]}`.
_CONTENTS_KEYS = ("library_contents", "sideboard_contents", "decklists")


def _own_entry_only(block: Any, viewer: Viewer) -> dict[str, Any]:
    """A `{username: ...}` block cut to the viewer's own entry.

    CR 401.2 keeps every library from every player, and the contents blocks
    are only ever the owner's own deck read back without its order. A viewer
    who is nobody gets `{}`, as does anything that is not the expected shape.
    """
    if not isinstance(block, dict) or not isinstance(viewer, str) or viewer not in block:
        return {}
    return {viewer: block[viewer]}


def _redact_known_cards(
    known: Any, viewer: Viewer, seen: frozenset[str] = frozenset()
) -> dict[str, Any]:
    """`serialize._known_cards_view`, as `viewer` may see it: its own entry.

    What one player knows is that player's alone. A look (CR 701.20e) is
    "shown only to the specified player", and even a public reveal's memory
    is a seat's own reasoning about the board, so an opponent never reads
    another seat's entry and a viewer who is nobody reads none. The one
    exception is CR 723.4: a player being controlled has their in-game known
    cards (hand, library) shown to their controller too, never their
    sideboard, which is outside the game.

    Fails closed. The entry is rebuilt from the parts this module
    recognises - card views that are dicts, library records with an integer
    `index_from_top` and a card view - and anything else is dropped rather
    than passed along: a record whose shape says nothing trustworthy about
    who was shown it is not shown to anyone. A hand or sideboard card is
    trimmed the way a graveyard card is (`_redact_cast_options`), since its
    affordances are its owner's.
    """
    if not isinstance(known, dict) or not isinstance(viewer, str):
        return {}
    redacted = {}
    for name in sorted(seen | {viewer}):
        entry = _redact_known_entry(known.get(name), viewer, seen)
        if entry is None:
            continue
        if name != viewer:
            # CR 723.4: what is visible to the controlled player now about
            # objects in the game - their own hidden cards they know - is the
            # controller's to see too. Their memory of another player's cards
            # is not visible to them now and stays theirs, and a sideboard is
            # outside the game.
            def own(card: Any, owner: str = name) -> bool:
                return (
                    isinstance(card, dict)
                    and (card.get("owner") or card.get("controller")) == owner
                )

            entry["hand"] = [card for card in entry["hand"] if own(card)]
            entry["library"] = [record for record in entry["library"] if own(record["card"])]
            entry["sideboard"] = []
        redacted[name] = entry
    return redacted


def _redact_known_entry(block: Any, viewer: str, seen: frozenset[str]) -> dict[str, Any] | None:
    """One player's `known_cards` entry, rebuilt from the parts this module
    recognises (see `_redact_known_cards`), or None when it is not one."""
    if not isinstance(block, dict):
        return None

    def cards(key: str) -> list[dict[str, Any]]:
        entries = block.get(key)
        if not isinstance(entries, list):
            return []
        return [
            _redact_known_card(card, viewer, seen)
            for card in entries
            if isinstance(card, dict) and card.get("id")
        ]

    library: list[dict[str, Any]] = []
    for record in block.get("library") or ():
        if not isinstance(record, dict):
            continue
        index = record.get("index_from_top")
        card = record.get("card")
        if type(index) is not int or not isinstance(card, dict) or not card.get("id"):
            continue
        source = record.get("source")
        library.append(
            {
                "index_from_top": index,
                "source": source if isinstance(source, str) else None,
                "card": _redact_known_card(card, viewer, seen),
            }
        )
    return {"hand": cards("hand"), "library": library, "sideboard": cards("sideboard")}


def _redact_known_card(
    card: dict[str, Any], viewer: Viewer, seen: frozenset[str] = frozenset()
) -> dict[str, Any]:
    """A known hidden card's view with its owner-only affordances removed."""
    trimmed = _redact_cast_options(card, viewer, seen)
    owner = card.get("controller") or card.get("owner")
    if "special_actions" in trimmed and owner != viewer and owner not in seen:
        trimmed = {key: value for key, value in trimmed.items() if key != "special_actions"}
    return trimmed


def _redact_player(player: dict[str, Any], viewer: Viewer) -> dict[str, Any]:
    """One entry of `players` (`serialize._player_view`), as `viewer` may see it.

    Everything on that block is public - life, counters, the pool, and the
    *counts* of each hidden zone - except `decklist`, which is the raw list
    this seat was booted from. A seat knows its own: CR 100.2a's constructed
    play is "a way of playing in which each player creates their own deck ahead
    of time", and CR 401.1 makes that deck their library at the start of the
    game. Nothing makes it the opponent's knowledge, and CR 401.2 - "players
    can't look at or change the order of cards in a library" - is the whole
    reason `libraries` is stripped from this view two lines below; handing over
    the decklist would give back by name exactly what that strips by object.

    So the field survives only on the viewer's own block. A bystander with no
    uid (`viewer is None`) reads nobody's, matching every other hidden field
    here: a caller that presents nothing must never see more than one that
    presents someone else's seat.

    **Unchanged once the game is over, on purpose.** CR 401.2 is about a
    library that is still being drawn from during play, in an order that
    must stay hidden; this function has nothing to do with a finished game,
    and A2's post-game reveal (`decks_api.game_seats`'s `reveal_all`) is
    deliberately not made here. `decklist` in fact never reaches this
    function at all in the current build - 2b's T8 moved the field off the
    state view onto the lobby's `/seats` route - so this docstring's claim is
    that even if it did, this redaction would still apply exactly as
    written, before and after `Game.is_over` (CR 104.1): the one place this
    api widens a post-game decklist is `/seats`, never the board state.
    """
    if "decklist" not in player or player.get("username") == viewer:
        return player
    return {key: value for key, value in player.items() if key != "decklist"}


def redact_pregame(pregame: dict[str, Any], viewer: Viewer) -> dict[str, Any]:
    """The CR 103.5/CR 103.6 pregame block (`opening.pregame_view`), as
    `viewer` may see it.

    Who owes a declaration, how many mulligans each seat has taken, how many
    cards keeping would cost them, and whose CR 103.6 turn it is are all
    public - they are the visible half of a mulligan across a real table.
    `opening_hand_options` and `opening_hand_notices` are not: they tell which
    cards sit in a player's opening hand, and CR 402.3 says "a player can't look
    at the cards in another player's hand". Each seat keeps its own list and gets
    an empty one for everybody else, the same shape `hands` uses.
    """
    redacted = dict(pregame)
    for key in ("opening_hand_options", "opening_hand_notices"):
        if isinstance(by_seat := pregame.get(key), dict):
            redacted[key] = {
                name: (entries if name == viewer else []) for name, entries in by_seat.items()
            }
    return redacted


def _redact_facedown_card(
    card: dict[str, Any], viewer: Viewer, seen: frozenset[str] = frozenset()
) -> dict[str, Any]:
    """A card in a shared, public zone (CR 400.2), as `viewer` may see it.

    Exile is public - everybody sees a pile exists and roughly what is in it -
    but CR 406.3 lets a card sit there face down (foretell, CR 702.143a), and
    CR 703's face-down rule is the same "no name, no text, no characteristics
    visible" whoever is looking, except a player the engine lets look
    (`serialize.may_look`, which its owner need not be) and the admin.

    `exile_pile` (the marker/owner/turn-exiled fact, CR 406.4) is not hidden
    by this - "there is a foretold card in exile, owned by alice" is public;
    only *which* card it is stays secret.
    """
    if card.get("face_up", True) or viewer is ADMIN:
        return card
    if _looks(card, viewer, seen):
        # An exiled card has no characteristics, so its `name` is blank even to a looker.
        shown = {key: value for key, value in card.items() if key != "lookers"}
        return {**shown, "name": shown.get("name") or shown.get("card_name")}
    return {
        "id": card.get("id"),
        "zone": card.get("zone"),
        "controller": card.get("controller"),
        "owner": card.get("owner"),
        "tapped": card.get("tapped"),
        "face_up": False,
        "name": "a face-down card",
        "card_name": None,
        "exile_pile": card.get("exile_pile"),
    }


def _looks(card: dict[str, Any], viewer: Viewer, seen: frozenset[str]) -> bool:
    return not ({viewer} | seen).isdisjoint(card.get("lookers") or ())


#: What a face-down permanent or spell shows everyone (CR 708.2, CR 708.5).
_FACE_DOWN_PUBLIC = (
    "id",
    "name",
    "kind",
    "zone",
    "controller",
    "owner",
    "tapped",
    "face_up",
    "counters",
    "damage",
    "summoning_sick",
    "type_line",
    "power",
    "toughness",
    "colors",
    "mana_value",
    "keywords",
    "targets",
    "target_refs",
    "target_states",
    "attached_to",
    "status",
)


def _redact_facedown_object(
    card: dict[str, Any], viewer: Viewer, seen: frozenset[str] = frozenset()
) -> dict[str, Any]:
    """A battlefield or stack entry: a face-down one of someone else's keeps only its
    face-down characteristics."""
    if card.get("face_up", True) or viewer is ADMIN:
        return card
    if _looks(card, viewer, seen):
        return {key: value for key, value in card.items() if key != "lookers"}
    stub = {key: card[key] for key in _FACE_DOWN_PUBLIC if key in card}
    if "status" in stub:
        # A door names a face of the hidden card.
        status = {k: v for k, v in stub.pop("status").items() if k != "unlocked_doors"}
        if status:
            stub["status"] = status
    return {**stub, "card_name": None, "mana_cost": None, "oracle_text": None, "abilities": []}


#: What a viewer reads of a card that went where they may not know it. A face-down card
#: in exile shows its id to everybody, so the id would say where it went.
_MOVED_NAME = "a hidden card"
_MOVED_ID = "hidden"


def _redact_moved(
    entry: dict[str, Any], viewer: Viewer, seen: frozenset[str] = frozenset()
) -> dict[str, Any]:
    """A stack entry whose source or target now sits in a hidden zone says
    neither where that is nor which object it is now (CR 400.2)."""

    def keep(ref: dict[str, Any], **hidden: Any) -> dict[str, Any]:
        if "lookers" not in ref:
            return ref
        shown = {key: value for key, value in ref.items() if key != "lookers"}
        return shown if _looks(ref, viewer, seen) else {**shown, **hidden}

    entry = dict(entry)
    if "target_states" in entry:
        pairs = list(zip(entry["target_refs"], entry["target_states"], strict=True))
        entry["target_refs"] = [
            {**ref, "id": _MOVED_ID, "name": _MOVED_NAME}
            if "lookers" in state and not _looks(state, viewer, seen)
            else ref
            for ref, state in pairs
        ]
        entry["targets"] = [ref["name"] for ref in entry["target_refs"]]
        entry["target_states"] = [keep(state, zone=None, owner=None) for _, state in pairs]
    if "source" in entry:
        entry["source"] = keep(entry["source"], zone=None, id=None)
    return entry


def _redact_cast_options(
    card: dict[str, Any], viewer: Viewer, seen: frozenset[str] = frozenset()
) -> dict[str, Any]:
    """A graveyard/exile card's `cast_options` (`serialize._cast_options_of`),
    as `viewer` may see it.

    Graveyard and exile only. A hand card carries the same field, and is
    covered by `redact_view` emptying `hands` wholesale rather than by this
    function - see that docstring.

    Graveyard and exile are public zones (CR 400.2) - the card underneath
    this field is never hidden, and this function does not touch any of the
    rest of the card's view. What it hides is narrower: `cast_options` is the
    *affordance* of casting this specific card ("you, specifically, may cast
    this with Flashback for {1}{W}{U} right now"), and CR 601.2b's keyword
    permissions on a card sitting off the battlefield are permissions to a
    *player* - `_cast_options_of` always builds them for the card's own
    controller-or-owner, because that is the only player who could ever hold
    one. So the field is kept for that player's own view, the same "own block
    only" treatment `_redact_player` already gives `decklist`, and dropped for
    everyone else - an opponent reading this card's row does not need a
    ready-made list of what its owner could do with it next.

    `None` when the field is not present at all (a card in a zone
    `_cast_options_of` never adds it to, or one with no live option) - the
    ordinary case, left untouched."""
    if "cast_options" not in card or viewer is ADMIN:
        return card
    owner = card.get("controller") or card.get("owner")
    if viewer is not None and (owner == viewer or owner in seen):
        return card
    return {key: value for key, value in card.items() if key != "cast_options"}


def _redact_permission(
    entry: dict[str, Any], viewer: Viewer, seen: frozenset[str] = frozenset()
) -> dict[str, Any]:
    """One `play_permissions` entry (`serialize._play_permission_view`), as
    `viewer` may see it. Every permission this engine grants today names a
    card that is already public (a flashback grant's graveyard card, a card
    exiled face up and made playable "this turn"), so there is nothing to
    hide in practice - but the entry nests a full card
    view under `"card"`, the same shape `exile` carries, so a hypothetical
    future permission over a face-down card is still covered the same way
    `_redact_facedown_card` already covers `exile`, rather than assuming this
    stays true forever."""
    card = entry.get("card")
    if not isinstance(card, dict):
        return entry
    return {**entry, "card": _redact_facedown_card(card, viewer, seen)}


def _card_lookup(view: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Every *object* a pending decision can name, by id, from the
    *unredacted* view.

    Used only to resolve the specific ids a pending decision names for the
    player it names them to - never exposed wholesale. Includes hidden zones
    (hands, libraries, sideboards) precisely because those are the zones a
    `SCRY`/`SURVEIL`/library-sourced `CHOOSE_CARDS` decision draws its
    candidates from.

    The stack is walked alongside them, and it is the one zone here that is
    not a list of cards. CR 113.1c: "an ability can be an activated or
    triggered ability on the stack. This kind of ability is an object", and
    CR 603.3 puts a triggered ability there "as an object that's not a card" -
    so an id a decision names can be an `AbilityOnStack.id`, which no card
    index can ever match. `CHOOSE_TARGETS` already offers one (CR 115.2 lets a
    spell or ability target an ability on the stack, and `decisions.
    _target_view` carries it as a `card`-kinded ref for exactly that reason).
    Without this, every such id resolved to nothing and the deciding seat was
    shown bare hex.

    `ORDER_TRIGGERS` (CR 603.3b) is never found here, and never will be: its
    batch is asked about one step *before* CR 603.3 puts anything on the
    stack, so no zone this function walks - the stack included - ever holds
    it. `_ability_lookup` below, not this function, is what names that kind:
    the engine stamps its ids' details directly onto the question rather
    than leaving them for a board lookup to resolve.

    Nothing is widened by including it: CR 400.2 lists the stack among the
    public zones - "public zones are zones in which all players can see the
    cards' faces ... graveyard, battlefield, stack, exile, ante, and command
    are public zones" - so a stack object's identity is already visible to
    everyone at the table, unlike the hands and libraries above it. The entry
    is `serialize._stack_view`'s own, so an ability arrives carrying its
    source's printed name and the ability's own text, which is what tells two
    triggers of the *same* permanent apart.
    """
    lookup: dict[str, dict[str, Any]] = {}
    for zone_key in ("hands", "libraries", "sideboards", "graveyards"):
        for cards in view.get(zone_key, {}).values():
            for card in cards:
                lookup[card["id"]] = card
    for card in view.get("battlefield", []):
        lookup[card["id"]] = card
    for obj in view.get("stack", []) or ():
        object_id = obj.get("id")
        if object_id is not None:
            lookup[object_id] = obj
    return lookup


def _ability_lookup(pending: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The pending question's own `card_details`, by id - `decisions.
    PendingDecision.abilities`' stamped entries, unredacted, as `to_view`
    already put them on `pending`. `redact_pending_decision` reads this as
    its fallback for an id `_card_lookup` cannot resolve: CR 603.3b's
    `ORDER_TRIGGERS` batch is in no zone at all when it is asked (one step
    before CR 603.3's "its controller puts it on the stack"), so this is the
    only source that can ever name it, on either api read path."""
    return {
        entry["id"]: entry
        for entry in pending.get("card_details") or ()
        if isinstance(entry, dict) and entry.get("id") is not None
    }


def _hidden_card_ids(view: dict[str, Any], viewer: Viewer) -> set[str]:
    """The ids of every card in a zone `viewer` cannot see, from the
    *unredacted* view: every library and sideboard, and every hand but the
    viewer's own (CR 400.2 makes the library and the hand hidden zones; CR
    402.3: "a player can't look at the cards in another player's hand")."""
    hidden: set[str] = set()
    seen = seen_by(view, viewer)
    for zone_key in ("libraries", "sideboards"):
        for cards in view.get(zone_key, {}).values():
            hidden.update(card["id"] for card in cards)
    for name, cards in view.get("hands", {}).items():
        if name != viewer and name not in seen:
            hidden.update(card["id"] for card in cards)
    return hidden


def redact_pending_decision(
    pending: dict[str, Any],
    viewer: Viewer,
    card_lookup: dict[str, dict[str, Any]] | None = None,
    hidden_ids: set[str] | None = None,
    *,
    seen: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """A pending decision, as `viewer` may see it.

    CR 101.4a lets a choice made in a hidden zone stay face down - "those
    cards may remain face down as they're chosen" - while still requiring the
    chooser to "clearly indicate which... they chose", i.e. that a choice is
    happening at all is not secret, only the identity of what was looked at.
    So a seat that is not the one deciding gets `{player, kind, prompt}` and
    nothing that names a card; the deciding player (and the admin, handled
    above) sees the rest - the candidates and how many to choose. While that
    player is controlled, `seen` (`seen_by`) carries them for their
    controller, who is the one answering (CR 723.4, CR 723.5).

    For the deciding player, `cards` stays a bare list of ids (existing
    callers - `decide`'s own `moved`/`card_ids` - answer by id, and changing
    that shape would break them), but `card_details` is rebuilt alongside it,
    positionally over `cards`: a `card_lookup` hit first (the full view of
    that id, resolved from wherever `_card_lookup` walked the *unredacted*
    board), and, for an id `card_lookup` does not have, the entry already
    stamped on `pending["card_details"]` by `decisions.PendingDecision
    .to_view` - `_ability_lookup`'s own fallback, `ORDER_TRIGGERS`'s only
    source (see `_card_lookup`'s own docstring for why that kind is never in
    `card_lookup`). An id that resolves to neither is skipped, same as
    always. Without this, a `scry`/`surveil` decision (CR 701.22a, CR
    701.25a - a *look*, shown only to the deciding player, CR 701.20e) or a
    library-sourced `choose_cards` left the deciding player nothing to read
    the ids against, because `libraries` is stripped for every non-admin
    viewer, including that viewer's own. `card_details` is scoped to only
    the ids this decision actually names - never the rest of the zone they
    came from - so this grants exactly the visibility the effect itself
    grants, no more. The key is omitted entirely when the result is empty,
    same as when it was never built at all.

    An id that names an object on the *stack* rather than a card resolves
    through `card_lookup` too (see `_card_lookup`), so a `CHOOSE_TARGETS`
    aimed at an ability (CR 115.2) is answered against a source name and the
    ability's own text rather than against a bare id.

    `source_card_id` goes only where the rest of the block goes, and even
    the deciding player gets `None` in its place when the asking object is
    in one of `hidden_ids` - a zone that viewer cannot see - so the id never
    points at a hidden card. The same nulling applies per `card_details`
    entry: an ability entry whose own `source_card_id` sits in `hidden_ids`
    is handed back with that one field nulled, never the whole entry
    dropped, so a client still gets the ability's name and text and simply
    cannot point at its source.
    """
    if viewer == pending.get("player") or pending.get("player") in seen:
        if hidden_ids and pending.get("source_card_id") in hidden_ids:
            pending = {**pending, "source_card_id": None}
        cards = pending.get("cards") or ()
        stamped = _ability_lookup(pending)
        details: list[dict[str, Any]] = []
        for card_id in cards:
            if card_lookup is not None and card_id in card_lookup:
                entry = card_lookup[card_id]
            elif card_id in stamped:
                entry = stamped[card_id]
            else:
                continue
            if hidden_ids and entry.get("source_card_id") in hidden_ids:
                entry = {**entry, "source_card_id": None}
            details.append(entry)
        if details:
            pending = {**pending, "card_details": details}
        elif "card_details" in pending:
            pending = {key: value for key, value in pending.items() if key != "card_details"}
        return pending
    # `{player, kind, prompt}` and nothing else, `generation` included: only
    # the deciding seat can answer, so only the deciding seat has any use
    # for the token that says which question it is answering. Handing it to
    # everyone would widen this payload for no one's benefit.
    return {
        "player": pending.get("player"),
        "kind": pending.get("kind"),
        "prompt": pending.get("prompt"),
    }


def redact_paused_pending(
    pending: dict[str, Any], view: dict[str, Any], viewer: Viewer
) -> dict[str, Any]:
    """A pending decision an acting route hands straight back in its own
    paused response, as `viewer` - that route's actor - may see it.

    The same rule `redact_view` applies to the state read's copy: the rest
    of the block only for the deciding seat, and `source_card_id` nulled when
    the asking object sits in a zone `viewer` cannot see. `view` is the
    *unredacted* state view of the committed game, the board a state read
    would redact this same question against.

    `card_details` does travel here now, for the question's own ability
    entries (`ORDER_TRIGGERS`'s `abilities`, stamped by `decisions
    .PendingDecision.to_view`) - `redact_pending_decision`'s `_ability_lookup`
    fallback needs no zone lookup, so it works from `pending` alone. Still
    no zone lookup of any kind happens here: `card_lookup` is left at its
    default `None`, so an id this route *could* resolve against the
    committed board (a real card or a stack object) is not - that stays the
    state read's own job."""
    if viewer is ADMIN:
        return pending
    seen = seen_by(view, viewer)
    redacted = redact_pending_decision(
        pending, viewer, hidden_ids=_hidden_card_ids(view, viewer), seen=seen
    )
    return _blind_prompt(redacted, view, viewer, seen)


def redact_snapshot(snapshot: dict[str, Any], viewer: str) -> dict[str, Any]:
    """One audit-log snapshot (`serialize.snapshot`), as a real seat may see
    it. Snapshots carry hands as plain name lists, never libraries, so only
    the hand needs blanking - to a same-length list of placeholders, so a
    reader can still count what it cannot name."""
    snapshot = dict(snapshot)
    snapshot["hands"] = {
        name: (names if name == viewer else ["<hidden>"] * len(names))
        for name, names in snapshot.get("hands", {}).items()
    }
    # A card face down in exile keeps its name in the line (CR 406.3): replace it.
    face_down = snapshot.pop("face_down", None)
    if face_down:
        exile = list(snapshot.get("exile") or [])
        for entry in face_down:
            if entry["zone"] == "exile":
                line = exile[entry["index"]]
                _, mark, host = line.partition(" (attached:")
                seen = viewer in entry.get("lookers", ())
                exile[entry["index"]] = (
                    f"{entry['name'] if seen else 'a face-down card'}{mark}{host}"
                )
        snapshot["exile"] = exile
    return snapshot


def _went_face_down(entry: dict[str, Any], viewer: Viewer) -> bool:
    """Whether the card this row names is the object it put face down, out of `viewer`'s sight:
    a foretell, or a cast whose spell (the topmost one, under any cast trigger) is face down.
    Another copy shown elsewhere says nothing about this one."""
    if entry.get("action") == "foretell":
        return True
    if entry.get("action") != "cast":
        return False
    snapshot = entry.get("snapshot") or {}
    spell = next(
        (
            index
            for index, item in reversed(list(enumerate(snapshot.get("stack") or [])))
            if item.get("kind") == "spell"
        ),
        None,
    )
    return any(
        face["zone"] == "stack" and face["index"] == spell and viewer not in face["lookers"]
        for face in snapshot.get("face_down", [])
    )


_HIDDEN_ZONES = {"hand", "library", "sideboard"}

#: Every field across the 19 notice shapes that carries a card's own printed
#: words rather than a bare number or id - `ModeNotice.mode_number` and this
#: module's own `zone`/`controller` bookkeeping are deliberately not here,
#: since neither names a card. `InterveningIfNotice.clause`,
#: `CastConditionNotice.condition`, and `OpeningHandNotice.card_name`/`.text`/
#: `.reason` (which quotes an unread rider) are the ones that are not plainly `text`
#: - see each notice's own model in the engine (`machines/triggers.py`,
#: `machines/opening_hand.py`).
_NOTICE_TEXT_FIELDS = ("text", "clause", "condition", "card_name", "reason")


def redact_event(event: Any, viewer: Viewer) -> Any:
    """One stored event (`events.py`), as `viewer` may see it. Each card reference says
    who saw the card when it happened, so the board of now is never asked. A card the
    viewer did not see keeps its id only where the id was on the table."""
    if isinstance(event, list):
        return [redact_event(item, viewer) for item in event]
    if not isinstance(event, dict):
        return event
    if "ref" not in event:
        return {key: redact_event(value, viewer) for key, value in event.items()}
    seen = event["see"] is None or viewer is ADMIN or viewer in event["see"]
    if seen:
        return {"id": event["ref"], "name": event["name"]}
    shown = {"id": event["ref"]} if event["pid"] else {}
    # A name that was said aloud (an ability's source) stays when the id does not.
    return {**shown, "name": event["name"]} if event.get("named") else shown


def redact_notices(notices: list[dict[str, Any]], viewer: Viewer) -> list[dict[str, Any]]:
    """`commands.run_command`'s new-notice records, as `viewer` may read
    them - one entry at a time, since a single command can raise notices
    about several different sources at once, each with its own zone and
    controller.

    Mirrors `redact_log_entry`'s own zone/owner guard just below
    (`_HIDDEN_ZONES`, `player`/`controller`) rather than sharing it directly:
    that guard runs only `isinstance(viewer, str)`, deliberately treating an
    anonymous read as the debugger's own full eye (see `app.game_log`'s own
    docstring) - correct for a snapshot nobody is hiding, wrong for a notice,
    which can name a card in a hand nobody asked to have named. Every viewer
    but `ADMIN` gets the same treatment here, anonymous included.

    `zone`/`controller` are read off the notice itself, not looked up here:
    `commands._new_notices` is the one place in the whole pipeline that still
    holds a live `Game` next to a freshly-appended notice, and this function
    - called again, later, against a notice already pulled back out of
    storage for a `GET .../log` read - has no `Game` left to ask. A
    `controller` of `None` (an unresolved source, or `OpeningHandNotice`'s
    own shape, which carries none at all) never counts as "this viewer's
    own", so a notice this function cannot positively clear is blanked for
    everyone but `ADMIN` - the same fail-closed posture the engine's own
    notice lists keep for a clause they could not read.
    """
    if viewer is ADMIN:
        return notices
    redacted: list[dict[str, Any]] = []
    for notice in notices:
        zone = notice.get("zone")
        controller = notice.get("controller")
        owns = controller is not None and controller == viewer
        if zone in _HIDDEN_ZONES and not owns:
            blanked = dict(notice)
            blanked["source_id"] = None
            blanked["source_name"] = "<hidden>"
            for field_name in _NOTICE_TEXT_FIELDS:
                if field_name in blanked:
                    blanked[field_name] = "<hidden>"
            redacted.append(blanked)
        else:
            redacted.append(notice)
    return redacted


def hides_script_run(entry: dict[str, Any], viewer: Viewer) -> bool:
    """Whether `entry` is a play-script run row (`audit.SCRIPT_RUN_ACTIONS`)
    that `viewer` may not know exists: anyone but the admin and the seat the
    run played for (an advisor resolves to that seat). Shared by
    `redact_log_entry` and `app.py`'s `game_review`, which drops these rows
    for the opponent even post-game."""
    if entry.get("action") not in SCRIPT_RUN_ACTIONS or viewer is ADMIN:
        return False
    player = (entry.get("detail") or {}).get("player")
    return not (isinstance(viewer, str) and player == viewer)


_REFUSED_PUBLIC = ("player", "allowed", "kind", "stale", "offered")


def _asks_about_public(entry: dict[str, Any]) -> bool:
    """Whether a `decide` row asks for targets of something everybody sees: its
    snapshot's stack or battlefield names it, and no face-down object bears that name."""
    detail = entry.get("detail") or {}
    asked = re.fullmatch(r"choose targets for (.+)", str(detail.get("prompt")))
    if detail.get("kind") != "choose_targets" or asked is None:
        return False
    name = asked[1]
    board = entry.get("snapshot") or {}
    if any(face.get("name") == name for face in board.get("face_down", [])):
        return False
    if any(item.get("name") == name for item in board.get("stack", [])):
        return True
    suffixes = (f"{name} (", f"{name} [", f"{name} dmg:")
    lines = (line.partition(": ")[2] for line in board.get("battlefield", []))
    return any(line == name or line.startswith(suffixes) for line in lines)


def redact_log_entry(entry: dict[str, Any], viewer: Viewer) -> dict[str, Any] | None:
    """One log entry, as `viewer` may read it - or `None` when `viewer` may
    not read that the row exists at all.

    Two guards, and they do not have the same audience:

    - the snapshot is filtered the way state is, and the card name blanked
      when the action itself put a card into (or read it out of) a hidden
      zone that is not the viewer's own. This is a *seat's* view, so it is
      applied only for a real seat uid - a `uid`-less read stays the
      debugger's full eye `audit.py` documents its snapshots for, exactly as
      it always was.
    - `legal_actions_before` is dropped unless the seat it was enumerated
      for (`legal_actions_for`, written by `audit.record` from
      `records.LegalActionsBefore`, never from anything the request body
      carried) is this viewer. This one applies to *every* non-admin
      viewer, a `uid`-less read included.

    The second guard is what makes this the same door `GET .../legal-actions`
    (T11) is: that endpoint refuses any caller who does not present the named
    player's own uid or the admin key, because the answer names cards in that
    player's hand. `legal_actions_before` is the exact same answer, written
    into the log instead of returned live. A caller who presents nothing must
    therefore see no more of it than one who presents garbage - and less than
    one who presents a real seat uid. The admin key is the single exemption,
    matching `legal-actions`'s own; `app.py`'s `GET .../log` skips this whole
    function only for `ADMIN`.

    Fails closed: an entry carrying actions with no `legal_actions_for` at
    all - a row written before this pairing existed, or by some future
    caller that forgets it - is redacted for every seat rather than shown to
    all of them.

    The `zone`/`to_zone` card-blanking below only catches actions that record
    one of those keys alongside the card (`add_card`, `move_card`) - see the
    report for what is not covered.

    **Another seat's refused attempts and questions.** For a real seat, another's
    refused row keeps only what says that something was refused (`_REFUSED_PUBLIC`)
    and a blank reason, and another's `decide` row loses the words of its question
    unless they are targets for something public (`_asks_about_public`).

    **A seat's own words are its own.** Two more guards, on the same "every
    non-admin viewer, `uid`-less included" footing as `legal_actions_before`:

    - `reasoning` - the acting seat's stated why - is dropped for anyone but
      the seat that wrote it. An opponent reading it live is reading the
      agent's mind mid-game, which is worth strictly more than seeing its
      hand.
    - a `plan_declared` row (`audit.PLAN_ACTION`) keeps only its `player`.
      Its detail is a whole turn's intent *and a prediction about the
      opponent*, declared before anything happened - the single most
      damaging thing in this ledger to hand the other seat. The row itself
      stays visible, because "bob declared a plan at this point" is public
      the way "bob took a long time" is; its content does not.
    - an `advice` row (`audit.ADVICE_ACTION`) keeps only its `player`, for
      exactly the same reason and by the same rule. A proposal names cards in
      the advised player's own hand, the targets it would pick and the mana it
      would spend, plus the advisor's reasoning for all of it - a plan
      declaration with the specifics filled in. Its author is that `player`:
      an advisor uid resolves to its human's username (`resolve_viewer`), so
      the human and the buddy advising it both read the row whole and nobody
      else reads any of it. "alice was given advice at this point" stays
      public, the way a plan declaration's own existence does.
    - a script-run row (`audit.SCRIPT_RUN_ACTIONS`) is dropped outright, the
      one row this function answers `None` for. A run names the script, its
      guides revision and the archetype the seat believes it faces, and even
      the bare fact that a script started at this step tells the opponent
      the seat is on autopilot; unlike a plan's existence, nothing about it
      is public at a real table.

    Both are keyed on `detail["player"]`, which is what the acting route
    recorded. That is safe *in this direction* and only in this direction:
    `detail["player"]` is caller-supplied on some routes, so trusting it
    could at worst let a caller hide its own words from itself, never reveal
    somebody else's - a request's `reasoning` is the reasoning that same
    request carried. Contrast `legal_actions_before`, which is server-computed
    hidden information about another seat and therefore must be keyed on
    `legal_actions_for` (see `records.LegalActionsBefore`).

    The post-game review (`review.py`) shows all of this, both seats, in
    full - that is what a review is for, and `app.py`'s `game_review`
    refuses to run at all until the game is over or ended.
    """
    entry = dict(entry)
    if viewer is not ADMIN:
        entry.pop("card_names", None)  # names by id of any zone (`audit.record`)
    detail_player = (entry.get("detail") or {}).get("player")
    # Fails closed, like `legal_actions_before` below: `viewer` has to be a
    # real seat *and* be this row's own actor. A `uid`-less read is
    # `None`, and a row nobody made carries no player - "None is None" must
    # not read as "this is your row".
    own = viewer is ADMIN or (isinstance(viewer, str) and detail_player == viewer)
    if hides_script_run(entry, viewer):
        return None
    if not own:
        entry["reasoning"] = None
        if entry.get("action") in (PLAN_ACTION, ADVICE_ACTION):
            entry["detail"] = {"player": detail_player} if detail_player else {}
    if not own and _went_face_down(entry, viewer) and "card" in (entry.get("detail") or {}):
        entry["detail"] = {**entry["detail"], "card": _HIDDEN}
    detail_notices = (entry.get("detail") or {}).get("notices")
    if detail_notices:
        entry["detail"] = {**entry["detail"], "notices": redact_notices(detail_notices, viewer)}
    if isinstance(viewer, str):  # a real seat - not admin, not "nobody"
        detail = entry.get("detail") or {}
        # Another seat's refused attempt never happened, and the engine's reason and
        # whatever the request spelled out by name may name cards still hidden.
        if not own and detail.get("allowed") is False:
            kept = {k: detail[k] for k in _REFUSED_PUBLIC if k in detail}
            entry["detail"] = {**kept, "reason": ""}
        # A question's words may name what only its own seat may see.
        elif (
            not own
            and entry.get("action") == "decide"
            and "prompt" in detail
            and not _asks_about_public(entry)
        ):
            entry["detail"] = {**detail, "prompt": ""}
        if entry.get("snapshot"):
            entry["snapshot"] = redact_snapshot(entry["snapshot"], viewer)
        # FD5 (2): `pre_state` is the same shape as `snapshot` (a game's very
        # first row only, when there is no earlier frame to reference
        # instead) - the same hidden zones, so it is filtered the same way.
        if entry.get("pre_state"):
            entry["pre_state"] = redact_snapshot(entry["pre_state"], viewer)
        detail = entry.get("detail") or {}
        zone = detail.get("zone") or detail.get("to_zone")
        owner = detail.get("player") or detail.get("controller")
        if zone in _HIDDEN_ZONES and owner != viewer and "card" in detail:
            entry["detail"] = {**detail, "card": "<hidden>"}
    if entry.get("legal_actions_before") is not None and entry.get("legal_actions_for") != viewer:
        entry["legal_actions_before"] = None
        entry["legal_actions_for"] = None
    return entry
