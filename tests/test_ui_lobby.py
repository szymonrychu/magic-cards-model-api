"""`web/src/logic/js/lobby_model.js`: the lobby's rows, ids, times and wait popup."""

from __future__ import annotations

from typing import Any

import pytest
from ui_node import requires_node, run_module

pytestmark = requires_node


GAMES = [
    {
        "game_id": "g1",
        "players": ["you", "bot"],
        "turn_number": 3,
        "phase": "precombat_main",
        "is_over": False,
        "agents": {"bot": {"model": "opus", "effort": "max", "max_thinking_tokens": None}},
        "seats": {"you": "u1"},
        "created_at": "2026-09-08T12:00:00+00:00",
    }
]
SAVED = [{"gameId": "g1", "uid": "u1", "aiUid": "u2"}]


def test_lobby_rows_join_server_games_with_saved_seats() -> None:
    rows = run_module("lobby_model.js", "m.lobbyViewModel(games, saved)", games=GAMES, saved=SAVED)
    assert rows == [
        {
            "gameId": "g1",
            "opponent": "bot",
            "turn": 3,
            "phase": "precombat_main",
            "over": False,
            "archived": False,
            "unloadable": None,
            "recordedEnding": None,
            "endedAt": None,
            "createdAt": "2026-09-08T12:00:00+00:00",
            "postGameWork": False,
            "model": "opus",
            "effort": "max",
            "myUid": "u1",
            "aiUid": "u2",
        }
    ]


GAMES_MIXED = [
    {
        "game_id": "g1",
        "players": ["you", "bot"],
        "turn_number": 3,
        "phase": "precombat_main",
        "is_over": False,
        "agents": {"bot": {"model": "opus", "effort": "max", "max_thinking_tokens": None}},
        # Both of this browser's own uids can land in `seats` here - the
        # human seat "you" (u1) and the AI seat "bot" (u2), since
        # `refreshGames` sends both uids in its `?uids=` query and the
        # server includes every `seats` entry whose uid is in that list.
        # "bot" is listed first on purpose - the row must still name "you"
        # as `me` (via the saved entry's own `uid`), not "whichever key
        # comes first".
        "seats": {"bot": "u2", "you": "u1"},
    },
    {
        # A game this browser never saved and holds no seat uid in -
        # `lobbyViewModel` must drop it, never fall back to treating
        # `players[0]` as "the opponent".
        "game_id": "g2",
        "players": ["stranger1", "stranger2"],
        "turn_number": 1,
        "phase": "beginning",
        "is_over": False,
        "agents": {},
        "seats": {},
    },
]
SAVED_MIXED = [{"gameId": "g1", "uid": "u1", "aiUid": "u2"}]


def test_lobby_view_model_keeps_only_owned_games_and_names_the_right_opponent() -> None:
    rows = run_module(
        "lobby_model.js", "m.lobbyViewModel(games, saved)", games=GAMES_MIXED, saved=SAVED_MIXED
    )
    assert len(rows) == 1
    assert rows[0]["gameId"] == "g1"
    assert rows[0]["opponent"] == "bot"
    assert rows[0]["myUid"] == "u1"


def test_a_game_the_server_no_longer_lists_stays_in_the_table_as_an_ended_one() -> None:
    """`DELETE /api/lobby/games/{id}` soft-deletes (`games.archived_at`) so a
    finished game stays reviewable - which is worth nothing if the browser
    throws away the seat uid the review needs. An ended game keeps its row,
    marked, with the opponent's name it was saved with."""
    rows = run_module(
        "lobby_model.js",
        "m.lobbyViewModel(games, saved)",
        games=[],
        saved=[
            {
                "gameId": "g1",
                "uid": "u1",
                "aiUid": "u2",
                "endedAt": "2026-09-08T20:00:00Z",
                "opponent": "bot",
            }
        ],
    )
    assert len(rows) == 1
    assert rows[0]["gameId"] == "g1"
    assert rows[0]["archived"] is True
    assert rows[0]["over"] is True
    assert rows[0]["opponent"] == "bot"
    assert rows[0]["myUid"] == "u1"


def test_a_live_game_is_not_marked_archived() -> None:
    rows = run_module("lobby_model.js", "m.lobbyViewModel(games, saved)", games=GAMES, saved=SAVED)
    assert rows[0]["archived"] is False


# A game the server lists but says this build cannot decode: `unloadable`
# carries the engine's own refusal, and every board-derived scalar is at its
# unknown value, exactly as `decks_api.LobbyGameSummary` describes.
GAMES_UNLOADABLE = [
    {
        "game_id": "g1",
        "players": ["you", "bot"],
        "turn_number": None,
        "phase": None,
        "is_over": False,
        "agents": {"bot": {"model": "opus", "effort": "max", "max_thinking_tokens": None}},
        "seats": {"you": "u1"},
        "unloadable": (
            "Game snapshot was written at schema_version=3, but this build "
            "decodes schema_version=5."
        ),
    }
]


def test_the_view_model_carries_the_reason_a_game_cannot_be_opened() -> None:
    rows = run_module(
        "lobby_model.js",
        "m.lobbyViewModel(games, saved)",
        games=GAMES_UNLOADABLE,
        saved=SAVED,
    )
    assert len(rows) == 1
    assert rows[0]["unloadable"] == GAMES_UNLOADABLE[0]["unloadable"]
    assert rows[0]["gameId"] == "g1"
    assert rows[0]["opponent"] == "bot", (
        "a game that cannot be decoded must still name who was playing it"
    )
    loadable = run_module(
        "lobby_model.js", "m.lobbyViewModel(games, saved)", games=GAMES, saved=SAVED
    )
    assert loadable[0]["unloadable"] is None


# ---------------------------------------------------------------------------
# cross-device: the owner arrives on a second computer with empty storage
# ---------------------------------------------------------------------------
#
# "User must be able to start a game on one computer and finish on the other."
# The server half is `decks_api.list_lobby_games` handing the *owner* the full
# `seats` map (`tests/test_lobby_cross_device.py`); this is the browser half.
# A fresh browser has nothing in `mcm.games.v1`, so `saved` is empty and every
# uid in the row comes from the server - which means `lobbyViewModel` can no
# longer lean on a saved entry to know which of the two seats is the human's.

#: One server row as the *owner* now receives it: both seats, no saved entry
#: anywhere. "bot" is listed first on purpose - the human seat must be picked
#: because it is the one with no agent, never because of key order.
GAMES_OWNED = [
    {
        "game_id": "g1",
        "players": ["you", "bot"],
        "turn_number": 3,
        "phase": "precombat_main",
        "is_over": False,
        "agents": {"bot": {"model": "opus", "effort": "max", "max_thinking_tokens": None}},
        "seats": {"bot": "u2", "you": "u1"},
    }
]


def test_an_owned_row_with_nothing_saved_still_renders_and_is_playable() -> None:
    """The defect, at the view-model level: a second computer holds no saved
    entry for this game at all, so the row exists only because the server said
    the logged-in user owns it. It must render (not be filtered out as "some
    other browser's game") and must carry a real `myUid`, or Open is dead."""
    rows = run_module("lobby_model.js", "m.lobbyViewModel(games, [])", games=GAMES_OWNED)
    assert len(rows) == 1
    assert rows[0]["gameId"] == "g1"
    assert rows[0]["myUid"] == "u1", "the human seat's uid, not the AI's"
    assert rows[0]["aiUid"] == "u2"
    assert rows[0]["opponent"] == "bot"
    assert rows[0]["model"] == "opus"


def test_the_human_seat_is_the_one_with_no_agent_not_the_first_key() -> None:
    """How "my seat" is told from the AI's with nothing saved: the row already
    carries `agents`, keyed by player name, so the seat that is *not* in it is
    the human's. Key order is the server's dict iteration order and says
    nothing - here the AI seat comes first, and picking it would put the
    player in the bot's seat."""
    rows = run_module("lobby_model.js", "m.lobbyViewModel(games, [])", games=GAMES_OWNED)
    assert rows[0]["myUid"] != "u2"
    assert rows[0]["myUid"] == "u1"


HUMAN_VS_HUMAN = [
    {
        "game_id": "g1",
        "players": ["alice", "bob"],
        "turn_number": 1,
        "phase": "beginning",
        "is_over": False,
        # No AI seat at all: `agents` is empty, so "the seat with no agent"
        # matches both. This must still produce a usable row rather than
        # throw or hand back a null uid.
        "agents": {},
        "seats": {"alice": "u1", "bob": "u2"},
    }
]


def test_a_human_vs_human_owned_row_still_gets_a_uid_and_no_ai_uid() -> None:
    rows = run_module("lobby_model.js", "m.lobbyViewModel(games, [])", games=HUMAN_VS_HUMAN)
    assert len(rows) == 1
    assert rows[0]["myUid"] in ("u1", "u2")
    assert rows[0]["opponent"] in ("alice", "bob")
    assert rows[0]["aiUid"] is None, "there is no AI seat to (re)start in this game"


def test_a_saved_uid_still_wins_over_the_no_agent_heuristic() -> None:
    """The pre-existing rule is unchanged where a saved entry exists: this
    browser's own `uid` names its seat, even if that seat happens to be the
    AI's (a browser that started the game holds both uids)."""
    rows = run_module(
        "lobby_model.js",
        "m.lobbyViewModel(games, saved)",
        games=GAMES_OWNED,
        saved=[{"gameId": "g1", "uid": "u2", "aiUid": "u1"}],
    )
    assert rows[0]["myUid"] == "u2"
    assert rows[0]["aiUid"] == "u1"


# The same row, for a game the ledger records as having ended
# (`decks_api.LobbyGameSummary.recorded_ending`). The board is still
# undecodable and still unopenable - but the review of it reads, rebuilt
# from that same ledger, so the door to it must be here.
GAMES_UNLOADABLE_ENDED = [{**GAMES_UNLOADABLE[0], "recorded_ending": 191}]


def test_the_view_model_carries_the_ledgers_record_of_an_ending() -> None:
    rows = run_module(
        "lobby_model.js",
        "m.lobbyViewModel(games, saved)",
        games=GAMES_UNLOADABLE_ENDED,
        saved=SAVED,
    )
    assert rows[0]["recordedEnding"] == 191
    plain = run_module(
        "lobby_model.js", "m.lobbyViewModel(games, saved)", games=GAMES_UNLOADABLE, saved=SAVED
    )
    assert plain[0]["recordedEnding"] is None


# --------------------------------------------------------------------------
# telling two games apart: a short game id, a relative timestamp, and
# newest-first ordering (see magic_cards_model_api.decks_api.
# list_lobby_games for the server half of the ordering fix)
# --------------------------------------------------------------------------


def test_short_game_id_is_the_first_eight_hex_chars() -> None:
    """The lobby row's disambiguator is the same prefix a human already sees
    in server logs and URLs - `game_id` is a bare `uuid4().hex`
    (`app.py`'s own docstring), so the first 8 chars is a short, stable slice
    of the real id, not a fabricated label."""
    assert (
        run_module("lobby_model.js", "m.shortGameId(id)", id="045634daabcffa11beef00112233445")
        == "045634da"
    )


def test_short_game_id_handles_a_missing_id() -> None:
    assert run_module("lobby_model.js", "m.shortGameId(id)", id=None) == "-"


def _iso_ms_before(now_ms: int, delta_ms: int) -> str:
    from datetime import UTC, datetime

    return datetime.fromtimestamp((now_ms - delta_ms) / 1000, tz=UTC).isoformat()


def test_relative_time_buckets() -> None:
    """Pure and deterministic: `nowMs` is passed explicitly rather than read
    from the wall clock, so this pins exact wording without being sensitive
    to when the test happens to run."""
    now = 1_800_000_000_000  # an arbitrary fixed instant, ms since epoch
    assert run_module("lobby_model.js", "m.relativeTime(iso, now)", iso=None, now=now) is None
    assert (
        run_module("lobby_model.js", "m.relativeTime(iso, now)", iso="not-a-date", now=now) is None
    )
    assert (
        run_module(
            "lobby_model.js",
            "m.relativeTime(iso, now)",
            iso=_iso_ms_before(now, 5_000),
            now=now,
        )
        == "just now"
    )
    assert (
        run_module(
            "lobby_model.js",
            "m.relativeTime(iso, now)",
            iso=_iso_ms_before(now, 3 * 60_000),
            now=now,
        )
        == "3m ago"
    )
    assert (
        run_module(
            "lobby_model.js",
            "m.relativeTime(iso, now)",
            iso=_iso_ms_before(now, 2 * 3_600_000),
            now=now,
        )
        == "2h ago"
    )
    assert (
        run_module(
            "lobby_model.js",
            "m.relativeTime(iso, now)",
            iso=_iso_ms_before(now, 5 * 86_400_000),
            now=now,
        )
        == "5d ago"
    )
    # Past the 30-day bucket, an absolute date rather than "40d ago" - by
    # that point "how long ago" is no longer the useful question.
    forty_days_iso = _iso_ms_before(now, 40 * 86_400_000)
    expected_date = forty_days_iso[:10]
    assert (
        run_module("lobby_model.js", "m.relativeTime(iso, now)", iso=forty_days_iso, now=now)
        == expected_date
    )
    # Clock skew (a timestamp that is technically in the future) must not
    # read as a negative duration - it reads the same as "just now".
    assert (
        run_module(
            "lobby_model.js",
            "m.relativeTime(iso, now)",
            iso=_iso_ms_before(now, -10_000),
            now=now,
        )
        == "just now"
    )


def test_row_timestamp_prefers_created_at_falls_back_to_ended_at() -> None:
    """The single "when" a row can show: `createdAt` for a live/listed row,
    `endedAt` for one only `mcm.games.v1` still remembers (the server no
    longer lists an archived game, so it never carries a `created_at`)."""
    assert (
        run_module(
            "lobby_model.js",
            "m.rowTimestamp(row)",
            row={"createdAt": "2026-09-01T00:00:00Z", "endedAt": "2026-09-05T00:00:00Z"},
        )
        == "2026-09-01T00:00:00Z"
    )
    assert (
        run_module(
            "lobby_model.js",
            "m.rowTimestamp(row)",
            row={"createdAt": None, "endedAt": "2026-09-05T00:00:00Z"},
        )
        == "2026-09-05T00:00:00Z"
    )
    assert (
        run_module(
            "lobby_model.js", "m.rowTimestamp(row)", row={"createdAt": None, "endedAt": None}
        )
        is None
    )


def test_ended_rows_sort_newest_ended_first() -> None:
    """Two browser-ended games this server no longer lists must still read
    newest-first, same as the live rows above them - `lobbyViewModel` sorts
    them by `endedAt` itself since the server has nothing left to sort."""
    saved = [
        {
            "gameId": "old",
            "uid": "u1",
            "aiUid": "u2",
            "opponent": "bot",
            "endedAt": "2026-09-01T00:00:00Z",
        },
        {
            "gameId": "new",
            "uid": "u3",
            "aiUid": "u4",
            "opponent": "bot",
            "endedAt": "2026-09-08T00:00:00Z",
        },
    ]
    rows = run_module("lobby_model.js", "m.lobbyViewModel(games, saved)", games=[], saved=saved)
    assert [r["gameId"] for r in rows] == ["new", "old"]


def test_lobby_row_carries_the_server_created_at() -> None:
    rows = run_module("lobby_model.js", "m.lobbyViewModel(games, saved)", games=GAMES, saved=SAVED)
    assert rows[0]["createdAt"] == "2026-09-08T12:00:00+00:00"


# ---------------------------------------------------------------------------
# the create-game form: the buddy opt-in
# ---------------------------------------------------------------------------


def test_seat_entry_drops_a_buddy_on_an_ai_seat() -> None:
    entry = run_module(
        "lobby_model.js",
        "m.seatEntry({ username: 'bot', decklistText: 'd', ai: true, buddy: true })",
    )
    assert entry == {"username": "bot", "decklist_text": "d", "ai": True}
    human = run_module(
        "lobby_model.js",
        "m.seatEntry({ username: 'you', decklistText: 'd', ai: false, buddy: true })",
    )
    assert human == {"username": "you", "decklist_text": "d", "ai": False, "buddy": True}


def test_the_buddy_controls_follow_the_seat() -> None:
    """No settings sub-panel left to gate (2026-09-19) - the only thing a
    seat's AI-ness still decides is whether its buddy toggle is usable."""
    assert run_module("lobby_model.js", "m.buddyControlState({ ai: true })") == {
        "toggleDisabled": True
    }
    assert run_module("lobby_model.js", "m.buddyControlState({ ai: false })") == {
        "toggleDisabled": False
    }


# ---------------------------------------------------------------------------
# U1: "recording plays..." while the pod finishes its post-game work, then
# Replay + Forget once it has released itself
# ---------------------------------------------------------------------------
#
# `decks_api.LobbyGameSummary.post_game_work` (A3) is true on a finished row
# for as long as the AI seat's pod is still writing guides/reflection and has
# not released itself. `lobby_model.js` carries it through as `postGameWork`;
# `gameState` reads it alongside `over` to tell a still-working row from a
# released one.

GAMES_RECORDING = [
    {
        "game_id": "g1",
        "players": ["you", "bot"],
        "turn_number": 11,
        "phase": "postcombat_main",
        "is_over": True,
        "post_game_work": True,
        "agents": {"bot": {"model": "opus", "effort": "max", "max_thinking_tokens": None}},
        "seats": {"you": "u1"},
    }
]

#: Same finished game, released: `post_game_work` has gone false.
GAMES_RELEASED = [{**GAMES_RECORDING[0], "post_game_work": False}]


def test_a_finished_row_carries_post_game_work_from_the_server() -> None:
    recording = run_module(
        "lobby_model.js", "m.lobbyViewModel(games, saved)", games=GAMES_RECORDING, saved=SAVED
    )
    assert recording[0]["postGameWork"] is True
    released = run_module(
        "lobby_model.js", "m.lobbyViewModel(games, saved)", games=GAMES_RELEASED, saved=SAVED
    )
    assert released[0]["postGameWork"] is False
    # A row the server never sent `post_game_work` on (a live game, which
    # never carries the field at all) must default to false, never
    # `undefined` - `gameState` does a plain boolean read.
    live = run_module("lobby_model.js", "m.lobbyViewModel(games, saved)", games=GAMES, saved=SAVED)
    assert live[0]["postGameWork"] is False


def test_an_archived_row_never_reports_post_game_work() -> None:
    """An ended row is built entirely from `mcm.games.v1` - `list_lobby_games`
    has already dropped it, so there is no server field to read, and it must
    never be told apart from a released row by accident."""
    rows = run_module(
        "lobby_model.js",
        "m.lobbyViewModel(games, saved)",
        games=[],
        saved=[
            {
                "gameId": "g1",
                "uid": "u1",
                "aiUid": "u2",
                "endedAt": "2026-09-08T20:00:00Z",
                "opponent": "bot",
            }
        ],
    )
    assert rows[0]["postGameWork"] is False


# ---------------------------------------------------------------------------
# The wait popup: why a game cannot start, and the way on
# ---------------------------------------------------------------------------


def _places(reason: str | None, **more: Any) -> dict[str, Any]:
    empty = {"running": None, "places": None, "turn": None, "minutes": None, "resets_at": None}
    return {"reason": reason, **empty, **more}


_FULL = "All places are taken. "


@pytest.mark.parametrize(
    ("places", "text", "detail", "buttons"),
    [
        (
            _places("full", running=8, places=8, turn=7, minutes=25),
            _FULL + "About 25 minutes until the next one is free.",
            "8 of 8 games running, the next to end is in turn 7.",
            [],
        ),
        (
            _places("full", running=8, places=8, turn=2, minutes=65),
            _FULL + "More than an hour until the next one is free.",
            "8 of 8 games running, the next to end is in turn 2.",
            [],
        ),
        (
            _places("full", running=8, places=8),
            _FULL + "No time can be given.",
            "8 of 8 games running.",
            [],
        ),
        (
            _places("no_buddy", running=4, places=4, minutes=10),
            "All buddies are taken.",
            "",
            ["Start without a buddy", "Wait for a buddy"],
        ),
        (
            _places("weekly_limit", resets_at="2027-01-02T12:00:00Z"),
            "The AI has used its weekly budget. New games are possible again on 2 January, 12:00.",
            "",
            [],
        ),
        (_places("weekly_limit"), "The AI has used its weekly budget.", "", []),
        (_places(None, running=7, places=8), "A place is free.", "", ["Start"]),
    ],
)
def test_wait_popup_model(
    places: dict[str, Any],
    text: str,
    detail: str,
    buttons: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TZ", "UTC")  # the date is shown in the browser's own time
    view = run_module("lobby_model.js", "m.waitPopupModel(places)", places=places)
    assert (view["text"], view["detail"]) == (text, detail)
    assert [b["label"] for b in (view["main"], view["second"]) if b] == buttons
