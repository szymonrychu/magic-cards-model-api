"""HTTP endpoints the browser UI uses to boot and manage a lobby-booted game.

Mounted under `/api/lobby` (2b's T8, map's namespace split): every route in
this module is lobby-owned, and moved off the api-owned `/api` prefix so the
URL space itself already matches where each side of the eventual six-way cut
lives - the same reasoning `api_decks.py`'s docstring gives for the opposite
move (T5).

`serve.py` only boots games from `--deck`/`--match` command-line arguments,
read once at process start. A UI needs to boot a game *at request time*, from
a bundled `decks/*.txt` file or from text a human pasted or uploaded - so
`POST /api/lobby/games` calls the exact same engine path
(`decks.load_deck_into_game`, CR 103's whole start-of-game sequence) that
`serve.py`'s `_boot_from_spec` already uses, just from an HTTP body instead
of argv.

Deck resolution and legality themselves - `_resolve_all`,
`validate_decklist_text`, `GET /api/decks*`, `POST /api/decks/validate` -
moved to `api_decks.py` (2b's T5, map Finding 1): they need the engine and
`scryfall.py`, dependencies the lobby side of the eventual cut must not
carry. This module reaches that endpoint through `api_client.ApiClient`
rather than importing its function - the seam the cut later swaps for
`httpx` - so a decklist is still validated before either game is registered,
just not by importing the api component's internals to do it.

This module never touches game rules itself - every actual rule (construction
limits, CR 103's start-of-game sequence) is enforced by the engine through
`decks.py`. It only adapts an HTTP body to those existing calls.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request
from magic_cards_model.models import Match
from pydantic import BaseModel, Field, model_validator

from . import (
    ai_pregame,
    ai_seat,
    audit,
    game_access,
    lobby,
    matches,
    oidc,
    places,
    session_seats,
    user_decks,
)
from .agent_settings import AgentSettings, Effort
from .api_client import ApiClient, InProcessApiClient
from .decks import deck_support_warnings, load_deck_into_game, parse_decklist
from .play_records import SeatDeck, UserDeck
from .repository import RECENT_RECORDS_WINDOW, Advisor, GameUnloadable
from .schemas import DeckSupportWarning, DeckText, RequestModel, Username
from .sim.config import SimLimits
from .store import known_players, new_seat_uids, player_for_advisor_uid, store

router = APIRouter(prefix="/api/lobby", tags=["lobby"], route_class=game_access.GameAccessRoute)

#: A lobby game with no chooser draws its first player. The older tests turn this off, as
#: they script their games by seat order.
RANDOM_FIRST_PLAYER = True

#: The lobby's one dependency on the api component, for now an in-process
#: call (`api_client.py`'s own docstring). Module-level so a test can swap it
#: the way `store.py`'s singleton is swapped, without every call site taking
#: a client argument it has no other use for.
api_client: ApiClient = InProcessApiClient()


def max_live_games() -> int:
    """How many lobby-booted games may be live at once, `MAX_LIVE_GAMES` in
    the environment (default 4). Enforced by `start_game_from_decklists`
    against `store.live_ui_games()`; a finished game (`Game.is_over`, CR
    104.1) does not count against it, only End game frees up a live one."""
    return int(os.environ.get("MAX_LIVE_GAMES", "4") or 4)


#: The models a lobby AI seat may name (`MTG_SIM_CLAUDE_MODELS`), read once at
#: import so a bad sim env fails the process at startup, not as a 422 that
#: blames the player on every request.
ALLOWED_SEAT_MODELS: tuple[str, ...] = SimLimits.from_env(os.environ).claude_models


class NewUiPlayer(RequestModel):
    username: Username
    decklist_text: DeckText | None = None
    deck_id: str | None = None
    """One of the caller's own decks, instead of `decklist_text`."""
    ai: bool = False
    """Whether this seat is meant to be driven by the AI-seat runner - a UI
    hint only (`ai_seat.py` is a separate, opt-in call); carried here so the
    response can tell the UI which uid to auto-start without a second lookup."""
    buddy: bool = False
    """Whether this seat gets a **buddy** - an advisor (`repository.Advisor`)
    watching this player's own view, proposing plays and never making one
    (`game_access.py` refuses every mutating request an advisor uid makes).

    Creation-time only, by design: a buddy is minted here, with its own uid,
    and from then on it is restarted and stopped through the same
    `ai-seat/start|stop` routes a seat uses. There is no mid-game toggle.

    **Only with `ai: false`.** A buddy advises a human; an AI seat acts
    through its own seat uid and never reads the advice ledger, so the pair
    is refused rather than minting an advisor nothing would read."""
    model: str | None = None
    """This AI seat's Claude model (T-156), one of `MTG_SIM_CLAUDE_MODELS`;
    unset = the deployment default (`AGENT_DEFAULT_MODEL`). AI seats only."""
    effort: Effort | None = None
    """This AI seat's effort; unset = `AGENT_DEFAULT_EFFORT`. AI seats only."""

    @model_validator(mode="after")
    def _model_and_effort_need_an_ai_seat(self) -> NewUiPlayer:
        if (self.decklist_text is None) == (self.deck_id is None):
            raise ValueError(f"{self.username}: give one of decklist_text and deck_id")
        if (self.model or self.effort) and not self.ai:
            raise ValueError(f"{self.username}: model and effort apply to an ai seat only")
        if self.model:
            pooled = [model for model, _ in session_seats.pools_from_env(os.environ)]
            allowed = tuple(dict.fromkeys([*pooled, *ALLOWED_SEAT_MODELS]))
            if self.model not in allowed:
                raise ValueError(
                    f"{self.username}: model {self.model!r} is not allowed;"
                    f" use one of {', '.join(allowed)}"
                )
        return self

    def agent_settings(self) -> AgentSettings:
        """The settings this AI seat plays with: its own choices over the default."""
        base = AgentSettings.default(os.environ)
        return base.model_copy(
            update={"model": self.model or base.model, "effort": self.effort or base.effort}
        )


class NewUiGame(RequestModel):
    players: list[NewUiPlayer] = Field(min_length=2, max_length=2)
    seed: int | None = None


class NewUiGameResponse(BaseModel):
    game_id: str
    seat_uids: dict[str, str]
    admin_key: str | None = None
    ai_players: list[str]
    agents: dict[str, AgentSettings]
    """Every AI seat's model, effort and thinking budget - always
    `AgentSettings.default` (2026-09-19: model/effort/thinking budget are a
    fixed server-side deployment choice, not a per-request one any more, so
    this is never anything else)."""
    advisor_uids: dict[str, str] = {}
    """player name -> that player's buddy uid, for every seat the request
    asked a buddy for. A credential, handed back exactly as `seat_uids` is:
    to the caller that created the game and to nobody else (the lobby
    listing's own `advisors` re-answers it later, for the owner alone).

    Left unset - and so absent from the response entirely, under
    `response_model_exclude_unset=True` - for a game with no buddy, so a
    browser written before buddies existed reads exactly what it always
    read."""
    support_warnings: dict[str, list[DeckSupportWarning]] = {}
    """Flow 6 (W2): each player's `support_warnings`
    (`schemas.DeckSupportWarning`), carried straight through from the
    `api_client.validate_decklist` call this route already makes per player
    before booting - no second pass over the deck. Never a gate: a player
    with cards the engine does not fully support still boots, same as
    before this field existed."""


def boot_decklist_game(
    players: list[tuple[str, str, bool]],
    seed: int | None,
    owner_user_id: str | None,
    agents: dict[str, AgentSettings] | None = None,
    uids_by_player: dict[str, str] | None = None,
    on_the_play: str | None = None,
    random_first: bool = False,
    buddies: Sequence[str] = (),
) -> tuple[str, dict[str, str], Match]:
    """Boot one game from `(username, decklist_text, ai)` seats.

    Returns `(game_id, {player: seat_uid}, match)`. Does the boot the lobby
    route shares with Claude sim matches: `load_deck_into_game`, `store.create`,
    seat uids, decklists, AI seat settings and AI player registration, and the
    `create_game` audit record. It never reserves or attaches a lobby slot, so
    the game is not a UI game, is not listed by the lobby and does not count
    against `MAX_LIVE_GAMES`; the caller owns that and starting any seat.
    `agents` (player name to settings) overrides the recorded AI seat settings,
    which default to `AgentSettings.default`; the sim's Claude matches use it, and
    `uids_by_player` to hand a seat its uid before the boot.

    `store.create` is the api half's plain, cap-unaware create (M8: "the api
    half keeps a plain `create`") - not routed through `api_client.ApiClient`,
    which has no game-creation method of its own.

    Nothing runs CR 103.5 or CR 103.6 here. `Match.start_game` has already
    left the game resting in `Step.MULLIGAN` (turn 0), and the seats drive it
    from there through `POST /api/games/{id}/pregame/...` - see `opening.py`
    for why this used to be a background thread and why it must not be one.
    """
    match = load_deck_into_game(
        [(name, text) for name, text, _ in players],
        seed=seed,
        on_the_play=on_the_play,
        random_first=random_first,
    )
    game = match.games[-1]
    game_id = store.create(game, owner_user_id=owner_user_id)
    uids = new_seat_uids(game)
    if uids_by_player:
        uids = {uids_by_player.get(name, uid): name for uid, name in uids.items()}
    store.register_seats(game_id, uids)
    store.register_decklists(game_id, {name: text for name, text, _ in players})
    store.register_agent_settings(
        game_id,
        {
            name: (agents or {}).get(name) or AgentSettings.default(os.environ)
            for name, _, ai in players
            if ai
        },
    )
    ai_players = [name for name, _, ai in players if ai]
    if ai_players:
        store.register_ai_players(game_id, ai_players)
    audit.record(
        game_id,
        "create_game",
        # The seat of whoever started the game; `game.players` is in turn order.
        login_player=next((name for name, _, ai in players if not ai), None),
        players=[name for name, _, _ in players],
        buddies=list(buddies),
        source="ui",
        seed=str(match.seed),
        **({"first_player": match.first_players[-1]} if on_the_play or random_first else {}),
    )
    return game_id, {name: uid for uid, name in uids.items()}, match


@router.get("/places", response_model=places.Places)
def free_places(buddy: bool = False, seats: int = Query(1, ge=0, le=1)) -> places.Places:
    """Whether a game with an AI seat (none with `seats=0`) and with a buddy, if `buddy`,
    can start now, and if not, why and about how long it takes. Claims nothing."""
    if ai_seat.ai_seat_mode() != session_seats.MECHANISM:
        return places.Places()
    pool = next(iter(session_seats.pools_from_env(os.environ).values()))
    with places.hold([pool] * seats, int(buddy), keep=False) as answer:
        return answer


@router.post("/games", response_model=NewUiGameResponse, response_model_exclude_unset=True)
def start_game_from_decklists(req: NewUiGame, request: Request) -> dict[str, Any]:
    """Boot a new game from two decklists, right now, from an HTTP body -
    the request-time counterpart to `serve.py`'s `--deck`/`--match`, sharing
    its exact boot path (`decks.load_deck_into_game`): CR 103's registration,
    legality check, sideboard set-aside, seeded shuffles, and opening hands.

    Refuses (400, via the `ValueError`/`DeckIllegal` handlers already
    registered in `app.py`) with the same per-card detail
    `api_client.validate_decklist` reports, rather than booting a broken
    game - both decks are validated before either is registered.

    Games the lobby boots live side by side - starting one never ends
    another; `DELETE /api/lobby/games/{id}` (End game) is the only reset. Refuses
    (409) once `MAX_LIVE_GAMES` lobby games are already live, so the table
    does not grow without bound; ending one from the lobby frees a slot.
    """
    user = oidc.current_user(request)
    decks = own_deck_texts(req, request)
    return start_lobby_game(req, user.sub if user is not None else None, decks)


def own_deck_texts(req: NewUiGame, request: Request) -> dict[str, SeatDeck]:
    """Put the text of each named own deck into `req`; what the game keeps about each."""
    own: dict[str, UserDeck] = {}
    for index, player in enumerate(req.players):
        if player.deck_id is not None:
            deck = own[player.username] = user_decks.own_deck(request, player.deck_id)
            req.players[index] = player.model_copy(update={"decklist_text": deck.text})
    return {
        player.username: user_decks.seat_deck(player.decklist_text, own.get(player.username))
        for player in req.players
    }


class SlotTaken(Exception):
    """Another request made this game of the match; the one booted here is gone."""


Claim = Callable[[str, dict[str, AgentSettings]], bool]


def start_lobby_game(
    req: NewUiGame,
    owner_user_id: str | None,
    seat_decks: dict[str, SeatDeck],
    *,
    on_the_play: str | None = None,
    claim: Claim | None = None,
    own_places: Sequence[str] = (),
) -> dict[str, Any]:
    """Check the decks and the places, then boot and start one lobby game. Without
    `on_the_play` the first player is random. `claim` gets the booted game before anything
    is started for it, and may refuse it (`SlotTaken`)."""
    problems: dict[str, Any] = {}
    # Flow 6 (W2): the same `validate_decklist` call this route already made
    # per player, before booting anything, already answers `support_warnings`
    # too now - carried straight into the response below rather than
    # recomputed a second time.
    support_warnings: dict[str, Any] = {}
    for player in req.players:
        result = api_client.validate_decklist(player.decklist_text)
        if not result["valid"]:
            problems[player.username] = result["errors"]
        support_warnings[player.username] = result.get("support_warnings", [])
    if problems:
        raise ValueError(f"decklist(s) failed validation: {problems}")

    for player in req.players:
        if player.buddy and player.ai:
            # A buddy advises a human. An AI seat acts through its own seat
            # uid and never reads the advice ledger, so an advisor minted
            # here would propose into a stream with no reader - and in
            # kubernetes mode it would cost a second full Job (agent plus
            # driver) to do it. `docs/ai_buddy_brief.md` opens by telling the
            # advisor it sits beside a human; this is what makes that true.
            raise ValueError(
                f"{player.username}: a buddy advises a human seat - an ai seat plays "
                "through its own uid and never reads the advice its buddy would write"
            )
    # `AgentSettings.default(os.environ)` unless the AI seat names its own
    # model and/or effort (T-156, reversing 2026-09-19); the thinking budget
    # and a buddy's settings stay a deployment choice.
    agents = {player.username: player.agent_settings() for player in req.players if player.ai}
    if ai_seat.ai_seat_mode() == session_seats.MECHANISM:
        pools = session_seats.pools_from_env(os.environ)
        model, effort = next(iter(pools))
        for player in req.players:
            # A seat that named nothing takes the first pool when the default has none.
            if player.ai and not (player.model or player.effort):
                agent = agents[player.username]
                if (agent.model, agent.effort) not in pools:
                    agents[player.username] = agent.model_copy(
                        update={"model": model, "effort": effort}
                    )
        for name, agent in agents.items():
            if refused := session_seats.refusal_for(pools, agent.model, agent.effort):
                raise ValueError(f"{name}: {refused}")
    # Keyed by uid, never by name - `repository.Advisor`'s own docstring
    # gives the reason (two advisors on one seat, and an advisor on a seat
    # that is itself an AI seat, both collide in a name-keyed map), which is
    # also why this does not go through `register_agent_settings`.
    advisor_agent = AgentSettings.advisor_default(os.environ)
    advisors = {
        uuid4().hex: Advisor(player=player.username, agent=advisor_agent)
        for player in req.players
        if player.buddy
    }
    wanted: list[str] = []
    buddies = 0
    if ai_seat.ai_seat_mode() == session_seats.MECHANISM:
        wanted = [pools[(agent.model, agent.effort)] for agent in agents.values()]
        buddies = len(advisors)
    # The claimed places are held until the seats below have their own, or the start failed.
    with places.hold(wanted, buddies, own=own_places) as answer:
        if answer.reason:
            raise HTTPException(status_code=409, detail=answer.model_dump())
        return _boot_and_start(
            req, owner_user_id, agents, advisors, support_warnings, seat_decks, on_the_play, claim
        )


def _boot_and_start(
    req: NewUiGame,
    owner_user_id: str | None,
    agents: dict[str, AgentSettings],
    advisors: dict[str, Advisor],
    support_warnings: dict[str, Any],
    seat_decks: dict[str, SeatDeck],
    on_the_play: str | None,
    claim: Claim | None,
) -> dict[str, Any]:
    """Create the game in a lobby slot and start its AI seats and buddies."""
    # M8: reserve-then-create, never create-then-reserve. `reserve_slot`
    # claims one of `max_live_games()` slots atomically - counting live ui
    # games and every other outstanding reservation - before any of the
    # (real, sometimes slow) work below runs, so no concurrent request can
    # ever slip a `live_ui_games` count under the cap while this reservation
    # is outstanding. This is also what used to be a separate fast,
    # non-atomic pre-check ahead of `load_deck_into_game`'s real work: that
    # pre-check bought nothing `reserve_slot` doesn't already give for free
    # now that the cap decision itself no longer waits on deck construction.
    token = store.reserve_slot(max_live_games())
    if token is None:
        live = store.live_ui_games()
        raise HTTPException(
            status_code=409,
            detail=(
                f"{len(live)} games are already live, the cap is {max_live_games()}; "
                "end one from the lobby first"
            ),
        )
    try:
        game_id, seat_uids, _match = boot_decklist_game(
            [(player.username, player.decklist_text, player.ai) for player in req.players],
            seed=req.seed,
            owner_user_id=owner_user_id,
            agents=agents,
            on_the_play=on_the_play,
            random_first=on_the_play is None and RANDOM_FIRST_PLAYER,
            buddies=[advisor.player for advisor in advisors.values()],
        )
        if claim is not None and not claim(game_id, agents):
            store.delete(game_id)
            raise SlotTaken
        store.register_seat_decks(game_id, seat_decks)
        if advisors:
            store.register_advisors(game_id, advisors)
        store.attach(token, game_id)
    finally:
        # A no-op once `attach` above already resolved `token` on the
        # success path (`GameRepository.release`'s own docstring) - this is
        # the one call standing between a failed or raised create and a
        # permanently leaked reservation.
        store.release(token)
    ai_players = [player.username for player in req.players if player.ai]
    # The bot seats' pregame backstop. CR 103.5 needs every seat's declaration
    # and CR 103.6 hands the window to one seat at a time, so a bot seat that
    # goes quiet - and the headless `claude` subprocess demonstrably does,
    # exiting once it decides the pregame is "nothing to act on" - strands the
    # human at a panel no button of theirs can move. See `ai_pregame.py`.
    ai_pregame.start(game_id, ai_players)
    # Start each AI seat right away rather than making a human click a second
    # "start" button for a seat they already flagged `ai: true` - the
    # separate `POST .../ai-seat/start` route stays, both for a seat that
    # failed to auto-start and for a lobby rejoining an already-live game.
    # Guarded by `claude_available()` in subprocess mode (the same check
    # `AiSeatRegistry.start` makes internally) so a test posting here with
    # `ai: true` never spawns a real `claude` process just because one
    # happens to be on this machine's PATH.
    mode = ai_seat.ai_seat_mode()
    api_base = ai_seat.api_service_url()
    if mode != "subprocess" or ai_seat.claude_available():
        for player in req.players:
            if not player.ai:
                continue
            ai_seat.registry.start(
                uid=seat_uids[player.username],
                game_id=game_id,
                player=player.username,
                api_base=api_base,
                agent=agents[player.username],
            )
        # The buddies, beside them and through the same registry - the same
        # three mechanisms, the same idempotent start, the same never-raises
        # stance (`AiSeatRegistry.start`). A buddy that cannot start comes
        # back a `fallback`, pollable on `game_seats` for the UI to render;
        # it never fails this request, because the game is fully playable
        # without one.
        for uid, advisor in advisors.items():
            ai_seat.registry.start(
                uid=uid,
                game_id=game_id,
                player=advisor.player,
                api_base=api_base,
                agent=advisor.agent or AgentSettings.advisor_default(os.environ),
                role=ai_seat.ROLE_ADVISOR,
            )
    answer: dict[str, Any] = {
        "game_id": game_id,
        "seat_uids": seat_uids,
        "admin_key": store.admin_key(game_id),
        "ai_players": [player.username for player in req.players if player.ai],
        "agents": {name: settings.model_dump() for name, settings in agents.items()},
        "support_warnings": support_warnings,
    }
    if advisors:
        # Set only when there is one, so `response_model_exclude_unset=True`
        # leaves the key out entirely for every game that has no buddy.
        answer["advisor_uids"] = {advisor.player: uid for uid, advisor in advisors.items()}
    return answer


class LobbyGameSummary(BaseModel):
    game_id: str
    players: list[str]
    turn_number: int | None = None
    phase: str | None = None
    is_over: bool
    agents: dict[str, AgentSettings]
    seats: dict[str, str]
    advisors: dict[str, str] = {}
    """player name -> that player's buddy uid, under exactly the rule
    `seats` above follows: the uids the caller already presented in `?uids=`,
    or every one of them for the game's own **owner** and nobody else.

    A uid is a credential, and this is the only route that hands one back
    after creation - which is what makes a buddy survive a reload, and makes
    "start the game on one computer and finish on the other" cover the buddy
    too rather than stranding it. `{}` for a caller with neither claim, and
    for every game that has no buddy."""
    created_at: str | None = None
    active_player: str | None = None
    """Whose turn it is."""
    decks: dict[str, str] = {}
    """player name -> the name of the deck that seat plays. For the game's
    owner and nobody else: the owner chose both, and a seat's holder must not
    learn what the other side brought."""
    unloadable: str | None = None
    """Set only when this game's row exists but this build cannot decode the
    snapshot in it (`repository.GameUnloadable`) - the decoder's own message,
    verbatim, which for the case this exists for is the engine's
    `SchemaVersionMismatch` after `Game.CURRENT_SCHEMA_VERSION` moved past
    what the row was written at.

    Such a game is listed rather than dropped, and listed *fully*: `players`,
    `seats`, `agents` and `created_at` all come from columns that need no
    decoding, so the row still reads as the game the human remembers
    playing. Only `turn_number` and `phase`, which could have come from
    nowhere but the board, are `None`, and `is_over` is `False` (see
    `serialize.unloadable_game_summary` for why that is the honest value and
    why it matches what `MAX_LIVE_GAMES` counts). The lobby renders it
    unopenable and offers End game, which is what actually clears it."""
    recorded_ending: int | None = None
    """The `seq` of this game's `game_over` row (`audit.GAME_OVER_ACTION`),
    when the ledger holds one.

    **Computed only for an `unloadable` row**, and `None` on every other one.
    It is not a second opinion on `is_over`: for a row that decodes,
    `is_over` already answers this off the board, and paying a ledger read
    per game per 1.2s poll to answer it twice is exactly the N+1 the summary
    seam was cut to remove. For a row that does not decode there is no board
    to ask, and this is the only surviving record that the game reached CR
    104.1 - which is what lets the lobby offer that game's review knowing the
    review will actually read (`review.py` rebuilds it from the same ledger),
    instead of either hiding a reachable review or offering a button that
    409s. `None` here means "no ending is recorded", never "the game is still
    going": nothing about an undecodable board is knowable, which is why
    `is_over` stays `False` and the row still counts against
    `MAX_LIVE_GAMES`."""
    post_game_work: bool = False
    """True while this finished game's AI is still doing its post-game work
    - the reflection turn, the Opus review, the handover, and F1's follow-up
    DSL-development Job when the handover ended unfinished - on a seat or
    advisor uid of this game (`lobby.post_game_work`). The lobby renders such
    a row "recording plays..." with no Forget, Open or End; once every runner
    has released itself (or the bounded backstop released it) this goes
    false and the row offers Show thinking and Forget.

    **Computed only for an `is_over` row**, and `False` on every other one:
    asking means polling each runner (a driver's `/status`, a pod's phase),
    which a game still being played never needs."""


class LobbyGamesResponse(BaseModel):
    games: list[LobbyGameSummary]


def _recorded_ending(game_id: str) -> int | None:
    """The `seq` of this game's newest `game_over` row, or `None` if the
    ledger holds none - see `LobbyGameSummary.recorded_ending`.

    The bounded read (`recent_records`), never the whole ledger: this is on a
    listing route the browser polls, and a `game_over` row is written at the
    end of a game with very little after it - an undecodable game refuses
    every further action, so the only rows that can follow are the End that
    clears it.
    """
    window = store.recent_records(game_id, RECENT_RECORDS_WINDOW)
    for row in reversed(window):
        if row["payload"].get("action") == audit.GAME_OVER_ACTION:
            seq = row["seq"]
            return int(seq)
    return None


@router.get("/games", response_model=LobbyGamesResponse, response_model_exclude_unset=True)
async def list_lobby_games(request: Request, uids: str | None = None) -> dict[str, Any]:
    """Every lobby-booted game (`store.ui_games()` - not filtered to
    `live_ui_games()`, so a finished-but-not-yet-ended game still shows up for
    End game to clear), newest first, for the lobby's game list.

    Newest first, not the `created_at` ascending order this route used to
    answer with: the game a player wants from this list is almost always the
    one just played or still being played, and oldest-first put that game at
    the *bottom*, past however many older ones came before it. That is the
    condition the lobby UI defect traces to - the rows were indistinguishable
    and the one just played was not even the top row - and `created_at` was
    already a plain, indexable column the sort already keyed off, so this is
    a `reverse=True`, not a new query.

    `uids` is a comma-separated list of seat uids the caller holds, across
    every game it has ever seen - each game's `seats` in the response is
    filtered down to only the uids from that list which are actually seats of
    that game, so a browser never learns a uid that is not already its own.
    `uids` is optional and always was: a caller that presents none simply
    holds no seat capability, which for an authenticated **owner** is now the
    ordinary case rather than a dead end (below).

    OIDC-based user separation: a game this caller may not reach at all - an
    *owned* game (`game_access.py`) belonging to a different bearer token,
    with no uid from `uids` among its seats either - is dropped from the
    list outright, reusing that same `seats` computation as the "do I hold
    any capability for this one" signal rather than adding a second lookup.
    An unowned game (every game before this feature, and every game this
    deployment creates until an OIDC issuer is actually configured) is
    listed exactly as before - this route's one migration guarantee.

    **The owner gets the whole `seats` map, and is the only caller who
    does.** "User must be able to start a game on one computer and finish on
    the other" is the owner's own requirement, and a second browser has an
    empty `localStorage`: it can present no uid, so the `uids` filter would
    hand back `seats: {}` and the row would list but not open. Ownership
    already proves, by a locally-verified signature, that this caller is the
    person who created the game - strictly stronger than holding one of its
    uids - so it is the one identity that may be handed uids it did not
    present. Everyone else keeps the old rule exactly, and an ownerless game
    widens for nobody: the anonymous/dev path (`mise run dev`, the test
    server, and every game already in production) is untouched.
    `tests/test_lobby_cross_device.py` pins both halves.

    2b's T8 (map's S2): this used to build a full `serialize.state_view` per
    game just to pull `turn_number`/`step`/`winner`/`drawn` back out of it -
    the hot N+1 the browser's 1.2s poll paid for on every tick, times however
    many games are live. `api_client.game_summaries` answers every game's
    scalars in one call instead, through the same seam T5 built for deck
    validation - `players` and `agents` stay locally sourced (`store.get`,
    `store.agent_settings`), since neither ever needed the full board view
    either.
    """
    mine = {u for u in (uids or "").split(",") if u}
    user = oidc.current_user(request)
    game_ids = store.ui_games()
    summaries = api_client.game_summaries(game_ids)
    games = []
    for game_id in game_ids:
        # Per game, and around the *only* call here that decodes anything:
        # `ui_games`, `seat_uids`, `owner_user_id`, `agent_settings` and
        # `created_at` are all plain columns. One row this build cannot read
        # therefore costs exactly that row's board scalars and nothing else -
        # before this, it took the whole lobby down with it.
        unloadable: str | None = None
        try:
            game = store.get(game_id)
        except GameUnloadable as exc:
            game, unloadable = None, exc.reason
        summary = summaries.get(game_id)
        if unloadable is None and (game is None or summary is None):
            continue
        all_seats = {name: uid for uid, name in store.seat_uids(game_id).items()}
        seats = {name: uid for name, uid in all_seats.items() if uid in mine}
        all_advisors = {advisor.player: uid for uid, advisor in store.advisor_uids(game_id).items()}
        advisors = {name: uid for name, uid in all_advisors.items() if uid in mine}
        owner = store.owner_user_id(game_id)
        decks: dict[str, str] = {}
        if owner is not None and user is not None and user.sub == owner:
            # The owner, and only the owner, gets every seat of her own game -
            # this is what makes "start on one computer, finish on the other"
            # work at all. A browser she has never used holds nothing in
            # `localStorage`, so it sends no `uids` and `seats` above is empty;
            # without this the row lists but cannot be opened, which is the
            # defect. Nobody else is widened: a caller who is not the owner
            # (another logged-in user, or an anonymous browser holding a uid)
            # keeps the pre-existing guarantee that it never learns a uid it
            # did not already present.
            seats = all_seats
            advisors = all_advisors
            decks = {
                name: deck.deck_name
                for name, deck in store.seat_decks(game_id).items()
                if deck.deck_name
            }
        elif owner is not None and not seats:
            continue
        is_over = bool(summary["is_over"]) if summary else False
        if is_over and (opponent := matches.closed_opponent(game_id)) is not None:
            # Its uid would open the opponent's hand of a match still running.
            seats = {n: u for n, u in seats.items() if n != opponent or u in mine}
        games.append(
            {
                "game_id": game_id,
                # `known_players` for the undecodable case only: the seats
                # and decklists columns still name everyone who sat down, so
                # the row does not read as a game nobody played.
                "players": (
                    known_players(game_id) if game is None else [p.username for p in game.players]
                ),
                "turn_number": summary["turn_number"] if summary else None,
                "phase": summary["phase"] if summary else None,
                "active_player": summary["active_player"] if summary else None,
                "decks": decks,
                "is_over": is_over,
                "agents": {
                    name: settings.model_dump()
                    for name, settings in store.agent_settings(game_id).items()
                },
                "seats": seats,
                "advisors": advisors,
                "created_at": store.created_at(game_id),
                "unloadable": unloadable,
                # Only for the row that cannot be decoded - see
                # `LobbyGameSummary.recorded_ending` for why this is not
                # asked of every row.
                "recorded_ending": (None if unloadable is None else _recorded_ending(game_id)),
                # Only for a finished row - see `LobbyGameSummary.post_game_work`.
                "post_game_work": is_over and lobby.post_game_work(game_id),
            }
        )
    games.sort(key=lambda entry: entry["created_at"] or "", reverse=True)
    return {"games": games}


class SeatDetail(BaseModel):
    player: str
    uid: str | None = None
    """This row's credential - present only on a SEAT row, and only the
    entry matching the caller's own `uid` query parameter, or on every seat
    entry for the game's admin key. `None` for every other seat, and for a
    caller presenting nothing. **Never present at all on an advisor row.**

    A seat uid *is* the authority to act as that seat, for the life of the
    game, with no reference to who is logged in (`game_access.py`'s module
    docstring). Handing every one of them to any caller who knew the
    `game_id` therefore made this read a way to *obtain* an acting
    credential - which is exactly how the mtg-buddy advisor, a uid the
    server refuses to let act, could have got hold of its human's seat uid
    and acted as the human instead. Scoped the same way `decklist` below
    already was.

    An advisor's uid is held to the same rule from the other direction, and
    it is the one credential a buddy's whole read-only guarantee rests on:
    an advisor row names the advisor's presence, its player, its agent and
    its liveness, and says nothing about how to authenticate as it. The key
    is left *unset* on such a row rather than set to `None`, so
    `response_model_exclude_unset=True` drops it from the answer entirely
    instead of replying `uid: null`.
    """
    role: Literal["seat", "advisor"] = "seat"
    """What kind of credential this row describes, the same field and the
    same meaning `schemas.SeatLookupResponse.role` carries. Defaulted, and
    left unset on a seat row, so this route's answer for a game with no
    buddy is byte-identical to what it always was. It is declared here so
    the two seat-shaped responses this api has cannot drift into disagreeing
    about how a role is spelled."""
    agent: AgentSettings | None = None
    """This seat's `AgentSettings`, if it is an AI seat - `None` for a human
    one, same as `NewUiGameResponse.agents`."""
    ai_seat: dict[str, Any] | None = None
    """`ai_seat.registry.status(uid)` verbatim, or the same `not_started`
    fallback `GET .../ai-seat/status` used to hand back for an unstarted
    uid - `None` only means this seat's liveness was never tracked at all,
    which in practice never happens once a uid exists.

    Verbatim on a *seat* row. On an advisor row it is put through
    `_advisor_row_status` first, which takes the advisor uid out of it - see
    `uid` above for why that row may not name one."""
    decklist: str | None = None
    """This seat's own decklist text (`store.decklists`) - present only on
    the entry matching the caller's own `uid` query parameter, the same
    "own block only" rule `visibility._redact_player` enforced when this
    field still lived on the game server's state view. Never present with
    no `uid`, or one that opens no seat of this game."""
    support_warnings: list[DeckSupportWarning] = []
    """Flow 6 (W2): `decklist`'s own `support_warnings` - every card the
    engine does not fully support, computed from this same text once it is
    readable. Scoped exactly like `decklist` itself (own seat only, both
    revealed post-game the same way): a caller with no claim on this row
    gets `[]`, never a computed answer for a deck it cannot read."""


class GameSeatsResponse(BaseModel):
    seats: list[SeatDetail]


#: Status keys that spell an advisor's uid out in full, dropped whole from an
#: advisor's row rather than redacted: `prompt` is the brief with the uid
#: substituted into it (`ai_seat.build_prompt`) and `command` is the argv that
#: prompt is joined into (`ai_seat.command_for`), both handed back by a
#: `mechanism: "fallback"` start so a human holding the uid can run the session
#: by hand. Without the uid they are a wall of text nobody can act on, and the
#: human who *can* act on them reads them where the uid is already known:
#: `GET .../ai-seat/status?uid=<the advisor uid>`, which is unchanged.
_UID_BEARING_KEYS = ("uid", "prompt", "command")

#: What a redacted uid reads as. Named rather than blank so an operator
#: looking at a buddy's row sees that something was taken out, and why.
_REDACTED = "<advisor uid redacted>"


def _scrub(value: Any, uid: str) -> Any:
    """`value` with every occurrence of the full `uid` replaced - through
    dicts, lists and strings alike, because a status value is not always a
    flat string (`stdout_tail` and `stderr_tail` are lists of process
    output)."""
    if isinstance(value, str):
        return value.replace(uid, _REDACTED)
    if isinstance(value, dict):
        return {key: _scrub(item, uid) for key, item in value.items()}
    if isinstance(value, list):
        return [_scrub(item, uid) for item in value]
    return value


def _advisor_row_status(status: dict[str, Any], uid: str) -> dict[str, Any]:
    """One `ai_seat.registry.status` answer with the advisor uid taken out of
    it - keys and quoted occurrences both.

    An advisor's row on this broadly-readable route must carry no advisor uid
    at all (`SeatDetail.uid`), and a status dict names it in more places than
    the obvious one. Two passes, because the leaks are two different shapes:

    - **`_UID_BEARING_KEYS` are dropped.** Every producer names the uid it is
      about (`AiSeatRunner.status`, `K8sSeats.status`'s base, both fallback
      shapes), and a fallback also hands back the `prompt` and the `command`
      it was built from, each with the uid inside it.
    - **Whatever is left is scrubbed of the uid as a substring.** A value this
      module does not compose can still quote the credential: a kubernetes
      `reason` is `could not read pod status: {exc}`, and the exception is
      raised against a label selector of `mtg/seat-uid=<the full uid>`
      (`K8sSeats._pod`), so the uid rides out in the API error's own text. A
      subprocess runner's `stdout_tail` is the agent's own output, which
      quotes its credential freely. Neither key can be enumerated ahead of
      time, so the uid is removed by value rather than by name, which also
      covers the mechanism nobody has written yet.

    Doing it here, on the way out, rather than asking each producer not to say
    it, is what makes the guarantee hold for a status shape this module does
    not own: there is exactly one place a uid can reach an advisor row from,
    and this is it.

    `job` survives on a kubernetes status, uid prefix and all
    (`k8s_seats.job_name` truncates both ids to eight characters, so the
    scrub - which matches the whole uid - leaves it alone): it is what an
    operator greps for, the remaining 96 bits of the uid are not in it, and
    this same route already hands out every *seat* uid in full - so an
    attacker after a credential has a strictly better one to take, and
    dropping the Job name would cost the human the pod name without closing
    anything."""
    kept = {key: value for key, value in status.items() if key not in _UID_BEARING_KEYS}
    if not uid:
        # No credential to scrub for, and `str.replace("")` would splice the
        # marker between every character of every value.
        return kept
    return {key: _scrub(value, uid) for key, value in kept.items()}


def _support_warnings_for_decklist(text: str | None) -> list[dict[str, Any]]:
    """`decks.deck_support_warnings` for a seat row's own decklist text -
    `[]` for `None` (this caller has no claim on the row, or the game
    carries no decklist at all) without even parsing, and `[]` again on an
    unparsable list rather than raising: a game that already booted through
    `load_deck_into_game` proves its decklist parses, but this route reads
    it back from storage on every poll and must never break the seats
    listing over a card it cannot classify."""
    if not text:
        return []
    try:
        mainboard, sideboard = parse_decklist(text)
    except ValueError:
        return []
    return deck_support_warnings(name for _, name in [*mainboard, *sideboard])


@router.get(
    "/games/{game_id}/seats", response_model=GameSeatsResponse, response_model_exclude_unset=True
)
def game_seats(game_id: str, uid: str | None = None) -> dict[str, Any]:
    """2b's T8 (map's S6/S7): per-seat agent settings and liveness, in one
    answer. Replaces three things at once - `serialize._player_view` reading
    lobby-owned `agent_settings` *and* `decklists` on every state poll (S6),
    and the play UI's own separate 1.2s `/ai-seat/status` poll (S7) - with a
    single lobby-owned route the play UI now polls every 5s instead.

    `decklist` moved here rather than being dropped outright: it is still
    genuinely needed (`mtg_agent.driver.app`'s `seat_decklist`, matchup-guide
    selection - see `tests/driver/test_app.py`'s
    `test_the_real_game_server_carries_the_field_seat_decklist_reads`), and
    it is still hidden information while the game is live (CR 401.2:
    "players can't look at or change the order of cards in a library") - so
    it is redacted the same way `visibility._redact_player` redacted it on
    the old route: present only for the seat whose own `uid` the caller
    presents, absent for every other entry and for a caller with no `uid` or
    an unrecognised one.

    **Once the game is over (`Game.is_over`, CR 104.1), every seat's
    `decklist` opens to any credential of this game** - the operator, either
    seat, or a seat's advisor (`reveal_all`, below): the driver's post-game
    reflection identifies the opponent's deck exactly, from the list it was
    built from, rather than deducing an archetype from what it saw played.
    CR 401.2 protects a library that is still being drawn from in turn
    order; there is no such library once CR 104.1 has ended the game, so
    nothing it protects is still at stake. **This is `/seats` alone.** The
    state view (`GET /api/games/{id}`, `visibility._redact_player`) is
    unchanged before and after game over - it never carried `decklist` in
    the first place (2b's T8 moved the field here), and nothing in this task
    puts it back. A caller presenting nothing, or a uid this game does not
    know, still reads nobody's list either way.

    **`uid` is scoped exactly the same way**, and for a stronger reason: a
    seat uid is not a label, it is the authority to act as that seat
    (`SeatDetail.uid`). Handing every seat's uid to every caller made this
    permitted read a credential vending machine - the advisor credential,
    whose entire design is a uid that may read and may not act, could ask
    this route for its human's seat uid and then act as the human, with
    `game_access.py`'s gate never consulted. The `uid` echoed inside the
    `ai_seat` liveness block is redacted with it: it was the same secret,
    spelled twice, and nothing reads it (`ui/store.js` reads `state`,
    `mechanism`, `activity` and the error fields, never `uid`).

    The admin key is the one credential answered in full. It is the
    operator's own - `visibility.ADMIN`, already trusted with the whole
    board - and a harness holding it drives both seats by design.
    """
    game = store.get(game_id)
    if game is None:
        raise KeyError(f"no game {game_id}")
    agents = store.agent_settings(game_id)
    decklists = store.decklists(game_id)
    operator = bool(uid) and store.is_admin(game_id, uid)
    # Whose own block this caller is entitled to see, resolved from the one
    # credential it presented: its own seat, or - for a buddy reading the
    # deck it advises on - the human whose view its advisor uid opens. An
    # advisor sees exactly what its human sees (`visibility.resolve_viewer`,
    # and `game_access.py` lets every GET through for that reason), and its
    # human's own decklist is part of that; without it the buddy's driver
    # cannot identify the deck it is advising on at all
    # (`mtg_agent.driver.app`'s `seat_decklist`). `None` for a caller that
    # presented nothing, or a uid this game does not know.
    own_block = (
        None
        if uid is None
        else (store.player_for_uid(game_id, uid) or player_for_advisor_uid(game_id, uid))
    )
    # Once the game is over (`Game.is_over`, CR 104.1), a credential of this
    # game - the operator, either seat, or a seat's advisor - identifies the
    # opponent's deck exactly rather than deducing an archetype from what it
    # saw played; see this function's own docstring above for why CR 401.2
    # no longer applies once play has ended. A caller that presents nothing,
    # or a uid this game does not know, still reads nobody's list:
    # `reveal_all` is gated on the same `operator`/`own_block` resolution
    # every other credential check on this route already uses, never widened
    # past it.
    reveal_all = game.is_over and (
        operator or (own_block is not None and not matches.closed_to(game_id, own_block))
    )
    seats = []
    for seat_uid, player in store.seat_uids(game_id).items():
        status = ai_seat.registry.status(seat_uid)
        own = operator or (uid is not None and uid == seat_uid)
        if status is not None and not own and "uid" in status:
            status = {**status, "uid": None}
        seats.append(
            {
                "player": player,
                "uid": seat_uid if own else None,
                # `.model_dump()`, not the bare `AgentSettings` instance: T1's
                # own lesson (`MEMORY.md`) - `response_model_exclude_unset=
                # True` tracks each *response* instance's own
                # `model_fields_set`, and a model FastAPI can serialize
                # as-is without reconstructing it keeps whatever that
                # instance's constructor happened to set explicitly
                # (`AgentSettings.default()` only ever names `model=`).
                # Handing over a plain dict with every key present forces
                # FastAPI to validate a fresh instance from it, marking all
                # three fields set - the same fix `_player_view` used to get
                # by construction when this field lived there.
                "agent": agents[player].model_dump() if player in agents else None,
                "ai_seat": status
                if status is not None
                else {"uid": seat_uid if own else None, "mechanism": None, "state": "not_started"},
                # `own_block`, not `own`: while the game is live, `decklist`
                # is never widened to the admin key (`own_block` resolves a
                # seat or an advisor credential, never `is_admin`) - the one
                # addition is the buddy reading the deck it advises on, which
                # is its human's own block and nothing more. `reveal_all`
                # (A2, above) is the one further widening, and only once the
                # game has ended: every row's `decklist`, including the
                # admin's, for any caller this route already trusted with
                # its own block.
                "decklist": (
                    own_decklist := (
                        decklists.get(player) if reveal_all or player == own_block else None
                    )
                ),
                # Flow 6 (W2): scoped exactly like `decklist` above, since it
                # is computed from that same text - a caller with no claim
                # on this row never triggers the computation at all.
                "support_warnings": _support_warnings_for_decklist(own_decklist),
            }
        )
    # The buddies, after the seats and WITHOUT their uids - see
    # `SeatDetail.uid`. `role` is what tells the two kinds of row apart, and
    # appending them last also keeps the first row for any given player the
    # seat row, which is what `mtg_agent.driver.app`'s `seat_decklist` reads.
    for advisor_uid, advisor in store.advisor_uids(game_id).items():
        status = ai_seat.registry.status(advisor_uid)
        seats.append(
            {
                "player": advisor.player,
                "role": ai_seat.ROLE_ADVISOR,
                # From the advisor's own entry, never the name-keyed
                # `agent_settings` map - `NewUiPlayer.buddy_agent` says why.
                "agent": None if advisor.agent is None else advisor.agent.model_dump(),
                "ai_seat": _advisor_row_status(status, advisor_uid)
                if status is not None
                else {"mechanism": None, "state": "not_started", "role": ai_seat.ROLE_ADVISOR},
            }
        )
    return {"seats": seats}


class EndGameResponse(BaseModel):
    game_id: str
    players: list[str]
    seats_invalidated: int
    advisors_invalidated: int = 0
    """How many buddy uids this game had, all of them released and
    invalidated with the seats (`lobby.reset_game`). Counted separately
    rather than folded into `seats_invalidated`, which means seats and is
    read that way by everything that already displays it."""
    watcher_stopped: bool
    ai_seats_released: list[dict[str, Any]]
    """Per-uid release detail from `ai_seat.registry.release` - shape varies
    by mechanism (`subprocess`/`wrapper`/`kubernetes`), and `lobby.py` (out
    of this task's file list) is what would need to change to make it a
    named component; left as the same honest `dict[str, Any]` T1 allowed for
    a genuinely dynamically-keyed field rather than forcing a wrong shape."""
    deleted: bool


@router.delete(
    "/games/{game_id}", response_model=EndGameResponse, response_model_exclude_unset=True
)
def end_lobby_game(game_id: str, uid: str | None = None, key: str | None = None) -> dict[str, Any]:
    """End game: the only reset there is now. `uid` must be a seat uid of
    this game, or `key` this game's admin key - anything else is refused (404)
    rather than letting an arbitrary caller end somebody else's game.

    **A game this build cannot decode can still be ended, and that is not
    incidental.** `_live_ui_game_ids` counts an undecodable live row against
    `MAX_LIVE_GAMES` (see its own note on why), so this route is the one
    thing standing between that decision and a lobby wedged forever. Nothing
    below it needs the board: the credential check reads the seats and
    admin-key columns, and `lobby.reset_game`'s delete is an `UPDATE`. So
    the existence check refuses to be the thing that fails - a row that is
    there but unreadable is *exactly* what this caller is asking to get rid
    of.
    """
    try:
        exists = store.get(game_id) is not None
    except GameUnloadable:
        exists = True
    if not exists:
        raise KeyError(f"no game {game_id}")
    allowed = (uid is not None and store.player_for_uid(game_id, uid) is not None) or (
        key is not None and store.is_admin(game_id, key)
    )
    if not allowed:
        raise KeyError("that uid is no seat in this game")
    return lobby.reset_game(game_id, reason="ended from the lobby")
