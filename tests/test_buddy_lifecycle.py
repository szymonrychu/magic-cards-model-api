"""The buddy: an advisor session, started beside the AI seats.

A buddy is an *advisor* (`repository.Advisor`) with a session behind it: opting
in at game creation, the role flowing through `AiSeatRegistry.start`,
restart/stop through the routes a seat already uses, and the release at End
game.

Three properties are load-bearing and each has a test of its own here,
because each one has already been got wrong somewhere:

1. **The advisor's `AgentSettings` live inside its own advisor entry**, never
   in `store.register_agent_settings`, which is keyed by *username*. The
   lobby's own seat resolution (`lobby_model.js`'s `seatsFromRow`) decides
   "me" = the seat with no entry in `agents`, so a buddy's settings filed
   under the human's name would make the browser think the human is the AI
   seat and hand them the wrong uid.
2. **No advisor uid appears in `GET /api/lobby/games/{id}/seats`.** A uid is
   a credential. That route hands every *seat* uid to any caller - a
   pre-existing hole, out of scope here - and adding the advisor's to it
   would be a new leak, so the advisor's presence, player and status are
   exposed there without it.
3. **A failed buddy is a fallback, never an error.** `AiSeatRegistry.start`
   never raises and a buddy is strictly optional to play, so a buddy that
   could not start comes back `mechanism: "fallback"` with the game fully
   playable.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from oidc_testkit import ISSUER, bearer_header, generate_keypair, jwks, token
from ui_node import requires_node, run_module

from magic_cards_model_api import ai_seat, session_seats
from magic_cards_model_api.agent_settings import AgentSettings
from magic_cards_model_api.store import store

LEGAL_DECK = "52 Mountain\n4 Grizzly Bears\n4 Lightning Bolt"
LEGAL_DECK_B = "52 Forest\n4 Grizzly Bears\n4 Lightning Bolt"


@pytest.fixture()
def no_operator(monkeypatch: pytest.MonkeyPatch) -> None:
    """Session mode with no operator configured, so no seat can start."""
    monkeypatch.setenv("AI_SEAT_MODE", "session")
    monkeypatch.delenv("SESSION_OPERATOR_URL", raising=False)
    session_seats.configure(None)


@pytest.fixture()
def refusing_operator(lobby_sessions: tuple, monkeypatch: pytest.MonkeyPatch) -> None:
    """An operator that takes no seat, so every start the lobby asks for fails."""

    def refuse(**kw: object) -> None:
        raise RuntimeError("no")

    monkeypatch.setattr(lobby_sessions[1].client, "send", refuse)


@pytest.fixture()
def fresh_registry(monkeypatch: pytest.MonkeyPatch) -> ai_seat.AiSeatRegistry:
    """Each test gets its own registry, so runners from one test never leak
    into another's uid namespace."""
    registry = ai_seat.AiSeatRegistry()
    monkeypatch.setattr(ai_seat, "registry", registry)
    return registry


def boot(
    client: TestClient,
    *,
    seed: int = 11,
    buddy: bool = True,
    ai: bool = True,
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    """One game from the lobby, exactly as the browser boots it: a human
    seat (`you`), optionally with a buddy, against an AI seat (`bot`)."""
    human: dict[str, Any] = {"username": "you", "decklist_text": LEGAL_DECK, "ai": False}
    if buddy:
        human["buddy"] = True
    response = client.post(
        "/api/lobby/games",
        json={
            "players": [human, {"username": "bot", "decklist_text": LEGAL_DECK_B, "ai": ai}],
            "seed": seed,
        },
        headers=headers or {},
    )
    assert response.status_code == 200, response.text
    return response.json()


# ---------------------------------------------------------------------------
# 1. opting in at game creation
# ---------------------------------------------------------------------------


def test_creating_a_game_with_a_buddy_mints_an_advisor_uid(client: TestClient) -> None:
    created = boot(client)
    assert list(created["advisor_uids"]) == ["you"]
    uid = created["advisor_uids"]["you"]
    # A minted uid, not a name: `uuid4().hex`, the same shape every seat uid
    # has, so nothing downstream can tell one kind of credential from the
    # other by looking at it.
    assert len(uid) == 32 and uid.isalnum()
    advisors = store.advisor_uids(created["game_id"])
    assert list(advisors) == [uid]
    assert advisors[uid].player == "you"


def test_a_game_with_no_buddy_answers_exactly_as_it_always_did(client: TestClient) -> None:
    created = boot(client, buddy=False)
    assert "advisor_uids" not in created
    assert store.advisor_uids(created["game_id"]) == {}


def test_the_buddys_agent_settings_live_in_the_advisor_entry(client: TestClient) -> None:
    """The verified trap: `store.agent_settings` is NAME-keyed, so a buddy's
    settings filed under the human's name would make the lobby read the human
    as the AI seat. Since 2026-09-19 the settings themselves are always the
    fixed server default (no request field can choose anything else), but
    the trap this test guards against is about *where* they land, not what
    they are."""
    created = boot(client)
    game_id = created["game_id"]
    advisor = store.advisor_uids(game_id)[created["advisor_uids"]["you"]]
    assert advisor.agent == AgentSettings.advisor_default({})
    assert "you" not in store.agent_settings(game_id)
    assert list(store.agent_settings(game_id)) == ["bot"]


def test_the_buddy_runs_opus_while_the_seat_orchestrator_runs_sonnet(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T6 owner decision: AGENT_DEFAULT_MODEL moves the seat to Sonnet, the
    buddy stays pinned to Opus through ADVISOR_MODEL (default claude-opus-5)."""
    monkeypatch.setenv("AGENT_DEFAULT_MODEL", "claude-sonnet-5")
    monkeypatch.delenv("ADVISOR_MODEL", raising=False)
    created = boot(client)
    game_id = created["game_id"]
    advisor = store.advisor_uids(game_id)[created["advisor_uids"]["you"]]
    assert advisor.agent is not None and advisor.agent.model == "claude-opus-5"
    assert store.agent_settings(game_id)["bot"].model == "claude-sonnet-5"
    # The restart path (`ai_seat_api._resolve`) resolves the same split.
    from magic_cards_model_api import ai_seat_api

    seat_uid = created["seat_uids"]["bot"]
    for uid, role, model in (
        (created["advisor_uids"]["you"], "advisor", "claude-opus-5"),
        (seat_uid, "seat", "claude-sonnet-5"),
    ):
        field = "advisor_uid" if role == "advisor" else "uid"
        req = ai_seat_api.StartAiSeat(**{field: uid})
        _, resolved_role, _, agent = ai_seat_api._resolve(game_id, req)
        assert (resolved_role, agent.model) == (role, model)


def test_buddy_agent_field_is_rejected_even_with_buddy_true(client: TestClient) -> None:
    """`buddy_agent` is gone from `NewUiPlayer` entirely (2026-09-19) - a
    request that still sends it is refused whether or not the seat
    legitimately wants a buddy, unlike the old rule this test used to pin
    (settings only accepted *with* `buddy: true`). `test_game_agent_settings.
    test_buddy_agent_field_is_rejected` covers the plain case; this is the
    one place that proves opting into a buddy for real does not let the
    field back in."""
    response = client.post(
        "/api/lobby/games",
        json={
            "players": [
                {
                    "username": "you",
                    "decklist_text": LEGAL_DECK,
                    "ai": False,
                    "buddy": True,
                    "buddy_agent": {"model": "opus"},
                },
                {"username": "bot", "decklist_text": LEGAL_DECK_B, "ai": True},
            ]
        },
    )
    assert response.status_code == 422


def test_a_buddy_on_an_ai_seat_is_refused(client: TestClient) -> None:
    """A buddy is a second pair of eyes for a HUMAN - the buddy brief
    says it sits beside one, and nothing else made that true. An
    AI seat acts through its own seat uid and never reads the advice ledger,
    so `{"ai": true, "buddy": true}` minted an advisor uid whose proposals
    nothing would ever read and, started a second session to write
    them.

    Refused for the same reason and in the same pass as the two settings
    checks beside it, and the message says why rather than only that it is
    not allowed."""
    response = client.post(
        "/api/lobby/games",
        json={
            "players": [
                {
                    "username": "bot",
                    "decklist_text": LEGAL_DECK,
                    "ai": True,
                    "buddy": True,
                },
                {"username": "you", "decklist_text": LEGAL_DECK_B, "ai": False},
            ]
        },
    )
    assert response.status_code == 400, response.text
    detail = response.json()["detail"]
    assert "bot" in detail
    assert "buddy" in detail
    assert "human" in detail, f"the refusal never says why a buddy needs a human seat: {detail!r}"


def test_a_buddy_on_an_ai_seat_mints_no_advisor_and_starts_nothing(
    client: TestClient, lobby_sessions: tuple, fresh_registry: ai_seat.AiSeatRegistry
) -> None:
    """The refusal is before any of the work: no game, so no advisor uid and
    nothing started for one."""
    before = set(store.ids())
    response = client.post(
        "/api/lobby/games",
        json={
            "players": [
                {"username": "bot", "decklist_text": LEGAL_DECK, "ai": True, "buddy": True},
                {"username": "you", "decklist_text": LEGAL_DECK_B, "ai": False},
            ]
        },
    )
    assert response.status_code == 400, response.text
    assert set(store.ids()) == before, "a refused boot still created a game"
    assert lobby_sessions[0].posts == [], "a refused boot still started something"


def test_the_buddy_is_started_beside_the_ai_seats(
    client: TestClient, lobby_sessions: tuple, fresh_registry: ai_seat.AiSeatRegistry
) -> None:
    created = boot(client)
    uid = created["advisor_uids"]["you"]
    status = fresh_registry.status(uid)
    assert status is not None, "the advisor was never started"
    assert status["role"] == "advisor"
    assert status["player"] == "you"
    assert status["pool"] == lobby_sessions[1].buddy_pool


# ---------------------------------------------------------------------------
# the advisor uid is owner-only, exactly as seat_uids already is
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def private_key():
    return generate_keypair()


@pytest.fixture()
def oidc_configured(monkeypatch: pytest.MonkeyPatch, private_key) -> None:
    monkeypatch.setenv("OIDC_ISSUER", ISSUER)
    monkeypatch.setenv("OIDC_JWKS_STATIC", json.dumps(jwks(private_key)))
    monkeypatch.delenv("OIDC_AUDIENCE", raising=False)
    monkeypatch.delenv("OIDC_JWKS_URL", raising=False)


def _row(client: TestClient, game_id: str, headers: dict[str, str], **params) -> dict | None:
    listing = client.get("/api/lobby/games", params=params, headers=headers).json()["games"]
    return next((g for g in listing if g["game_id"] == game_id), None)


def test_the_lobby_listing_hands_the_advisor_uid_to_the_owner_alone(
    client: TestClient, oidc_configured: None, private_key
) -> None:
    alice = bearer_header(token(private_key, sub="alice"))
    bob = bearer_header(token(private_key, sub="bob"))
    created = boot(client, headers=alice)
    game_id = created["game_id"]
    uid = created["advisor_uids"]["you"]
    mine = _row(client, game_id, alice)
    assert mine is not None and mine["advisors"] == {"you": uid}
    # Not the owner: the row is dropped entirely (an owned game nobody else
    # holds a capability for), which is strictly stronger than "listed
    # without the advisor uid" - assert it stays that way.
    assert _row(client, game_id, bob) is None
    # A browser holding only the human's seat uid sees the row, and no
    # advisor uid in it: a uid it did not present is a uid it must not learn.
    seat = created["seat_uids"]["you"]
    theirs = _row(client, game_id, {}, uids=seat)
    assert theirs is not None
    assert theirs.get("advisors", {}) == {}


# ---------------------------------------------------------------------------
# the lobby model still reads the human correctly
# ---------------------------------------------------------------------------


@requires_node
def test_the_lobby_model_still_identifies_the_human_with_a_buddy_present(
    client: TestClient, oidc_configured: None, private_key
) -> None:
    """`seatsFromRow` off the *real* row the server hands the owner. "me" is
    the seat with no `agents` entry, so this is the end-to-end guard that a
    buddy's settings never land under the human's name."""
    alice = bearer_header(token(private_key, sub="alice"))
    created = boot(client, headers=alice)
    row = _row(client, created["game_id"], alice)
    assert row is not None
    seats = run_module("lobby_model.js", "m.seatsFromRow(game, null)", game=row)
    assert seats["me"] == "you"
    assert seats["myUid"] == created["seat_uids"]["you"]
    assert seats["aiUid"] == created["seat_uids"]["bot"]


# ---------------------------------------------------------------------------
# 5. seat listing: the advisor's presence, without its uid
# ---------------------------------------------------------------------------


def _seats(client: TestClient, game_id: str, **params) -> list[dict[str, Any]]:
    response = client.get(f"/api/lobby/games/{game_id}/seats", params=params)
    assert response.status_code == 200, response.text
    return response.json()["seats"]


def test_game_seats_lists_the_advisor_with_its_role_player_and_status(
    client: TestClient, lobby_sessions: tuple, fresh_registry: ai_seat.AiSeatRegistry
) -> None:
    created = boot(client)
    rows = _seats(client, created["game_id"])
    advisors = [row for row in rows if row.get("role") == "advisor"]
    assert len(advisors) == 1
    advisor = advisors[0]
    assert advisor["player"] == "you"
    assert advisor["agent"]["model"] == "claude-opus-5"
    assert advisor["ai_seat"]["role"] == "advisor"
    # The seat rows are untouched and still say what they always said.
    seats = [row for row in rows if row.get("role", "seat") == "seat"]
    assert sorted(row["player"] for row in seats) == ["bot", "you"]


def test_no_advisor_uid_appears_in_the_game_seats_response(
    client: TestClient, lobby_sessions: tuple, fresh_registry: ai_seat.AiSeatRegistry
) -> None:
    """A uid is a credential. `game_seats` is readable by any caller, so the
    advisor's uid must not be anywhere in its body - not as a field, and not
    embedded in the liveness status either, which is where it leaked first:
    every `AiSeatRegistry` status dict names its own uid.

    Asserted with the buddy actually *running*, which is the case that has a
    status to leak through."""
    created = boot(client)
    uid = created["advisor_uids"]["you"]
    assert fresh_registry.status(uid) is not None, "this test needs a running buddy"
    body = client.get(f"/api/lobby/games/{created['game_id']}/seats").text
    assert uid not in body
    rows = _seats(client, created["game_id"])
    advisor = next(row for row in rows if row.get("role") == "advisor")
    assert "uid" not in advisor
    assert "uid" not in advisor["ai_seat"]


def test_no_advisor_uid_appears_before_the_buddy_has_started_either(
    client: TestClient,
) -> None:
    """The other half: a buddy that never started still has a row, and it
    still names no uid."""
    created = boot(client)
    uid = created["advisor_uids"]["you"]
    body = client.get(f"/api/lobby/games/{created['game_id']}/seats").text
    assert uid not in body


def test_no_advisor_uid_appears_in_a_failed_buddys_fallback_status(
    client: TestClient, refusing_operator: None, fresh_registry: ai_seat.AiSeatRegistry
) -> None:
    """The third shape: a buddy that *tried and could not* start."""
    created = boot(client)
    game_id, uid = created["game_id"], created["advisor_uids"]["you"]
    body = client.get(f"/api/lobby/games/{game_id}/seats").text
    assert uid not in body
    advisor = next(row for row in _seats(client, game_id) if row.get("role") == "advisor")
    assert advisor["ai_seat"]["mechanism"] == "fallback"
    assert "uid" not in advisor["ai_seat"]
    # And the row is still worth rendering: the reason survives.
    assert "did not take the seat" in advisor["ai_seat"]["reason"]


def test_an_advisor_uid_quoted_inside_a_status_value_is_redacted(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, fresh_registry: ai_seat.AiSeatRegistry
) -> None:
    """Dropping the keys known to carry a uid is not enough on its own,
    because a status value this module does not compose can quote one. So
    the advisor's row is scrubbed of the uid wherever it appears, not just
    where it is expected to."""
    created = boot(client)
    game_id, uid = created["game_id"], created["advisor_uids"]["you"]

    class QuotingSeats:
        def stop(self, uid: str) -> bool:
            return True

        def status(self, uid: str) -> dict[str, Any]:
            return {
                "uid": uid,
                "mechanism": "session",
                "state": "pending",
                "player": "you",
                "role": "advisor",
                "reason": f"could not read session status: (403) GET /v1/sessions?seat={uid}",
            }

    monkeypatch.setattr(
        fresh_registry, "_session", lambda asked: QuotingSeats() if asked == uid else None
    )
    body = client.get(f"/api/lobby/games/{game_id}/seats").text
    assert uid not in body
    advisor = next(row for row in _seats(client, game_id) if row.get("role") == "advisor")
    # Redacted, not dropped: the operator still learns what failed.
    assert "could not read session status" in advisor["ai_seat"]["reason"]
    assert "403" in advisor["ai_seat"]["reason"]


def test_an_advisor_uid_reads_its_humans_decklist_and_no_one_elses(
    client: TestClient,
) -> None:
    """An advisor sees exactly what its human sees (`visibility.
    resolve_viewer`), and the human sees their own decklist - which is also
    what lets the buddy identify the deck it is advising on."""
    created = boot(client)
    uid = created["advisor_uids"]["you"]
    rows = _seats(client, created["game_id"], uid=uid)
    by_player = {row["player"]: row for row in rows if row.get("role", "seat") == "seat"}
    assert by_player["you"]["decklist"] == LEGAL_DECK
    assert by_player["bot"].get("decklist") is None
    # And the seat row comes FIRST for a player who has both rows, which is
    # load-bearing: a reader takes the first
    # entry whose `player` matches, so an advisor row ahead of the seat's
    # would hand the buddy an empty decklist and no deck guide.
    mine = [row for row in rows if row["player"] == "you"]
    assert [row.get("role", "seat") for row in mine] == ["seat", "advisor"]


# ---------------------------------------------------------------------------
# 2/4. the role through the registry, and the never-raises stance
# ---------------------------------------------------------------------------


def test_a_buddy_that_cannot_start_is_a_fallback_not_an_error(
    no_operator: None, fresh_registry: ai_seat.AiSeatRegistry
) -> None:
    """No operator is the plain "nothing to run it with" case - the registry
    reports it and never raises, exactly as it does for a seat."""
    status = fresh_registry.start(
        uid="advisor-uid",
        game_id="g1",
        player="you",
        agent=AgentSettings(model="sonnet"),
        role="advisor",
    )
    assert status["mechanism"] == "fallback"
    assert status["role"] == "advisor"
    assert status["state"] == "not_started"
    assert status["reason"]


def test_a_failed_start_stays_pollable_as_a_fallback(
    no_operator: None, fresh_registry: ai_seat.AiSeatRegistry
) -> None:
    """A start that failed is only useful to the UI if it can still be
    *polled* - `pollSeats` reads `game_seats`, which reads
    `registry.status`."""
    started = fresh_registry.start(
        uid="advisor-uid",
        game_id="g1",
        player="you",
        agent=AgentSettings(model="sonnet"),
        role="advisor",
    )
    polled = fresh_registry.status("advisor-uid")
    assert polled is not None
    assert polled["mechanism"] == "fallback"
    assert polled["role"] == "advisor"
    assert polled["reason"] == started["reason"]
    # Released with the game like any other seat, and then genuinely gone.
    fresh_registry.release("advisor-uid")
    assert fresh_registry.status("advisor-uid") is None


def test_a_failed_buddy_leaves_the_game_fully_playable(
    client: TestClient, refusing_operator: None
) -> None:
    """The whole point of the never-raises stance: a buddy is optional to
    play. Creation succeeds, the game answers, and the human's own seat
    still acts."""
    created = boot(client)
    game_id = created["game_id"]
    assert client.get(f"/api/games/{game_id}").status_code == 200
    response = client.post(
        f"/api/games/{game_id}/pregame/mulligan",
        params={"uid": created["seat_uids"]["you"]},
        json={"player": "you", "take": False, "reasoning": "a playable seven"},
    )
    assert response.status_code == 200, response.text
    # And the buddy's own status says what went wrong, in the shape the UI's
    # AI panel already renders.
    rows = _seats(client, game_id)
    advisor = next(row for row in rows if row.get("role") == "advisor")
    assert advisor["ai_seat"]["mechanism"] == "fallback"
    assert "did not take the seat" in advisor["ai_seat"]["reason"]


# ---------------------------------------------------------------------------
# restart and stop, through the routes a seat already uses
# ---------------------------------------------------------------------------


def test_restart_and_stop_reuse_the_ai_seat_routes(
    client: TestClient, lobby_sessions: tuple, fresh_registry: ai_seat.AiSeatRegistry
) -> None:
    created = boot(client)
    game_id, uid = created["game_id"], created["advisor_uids"]["you"]
    stopped = client.post(f"/api/lobby/games/{game_id}/ai-seat/stop", json={"advisor_uid": uid})
    assert stopped.status_code == 200, stopped.text
    assert stopped.json() == {"stopped": True}
    # Started again through the same route a seat restarts through, and the
    # advisor's own agent settings - which live in its advisor entry, not in
    # the name-keyed agent map - are what it comes back as.
    restarted = client.post(f"/api/lobby/games/{game_id}/ai-seat/start", json={"advisor_uid": uid})
    assert restarted.status_code == 200, restarted.text
    assert restarted.json()["role"] == "advisor"
    assert restarted.json()["player"] == "you"


def test_the_advisor_uid_in_the_credential_field_is_refused_by_the_gate(
    client: TestClient,
) -> None:
    """`game_access._credentials` reads a body's own `uid` as the CALLER's
    credential, and an advisor credential is read-only - so the advisor uid
    goes in `advisor_uid`, naming the target, and the caller authorises
    itself the way it always did. Pinned here so the two fields cannot be
    quietly collapsed back into one."""
    created = boot(client)
    game_id, uid = created["game_id"], created["advisor_uids"]["you"]
    refused = client.post(f"/api/lobby/games/{game_id}/ai-seat/start", json={"uid": uid})
    assert refused.status_code == 404
    assert refused.json()["detail"] == f"no game {game_id}"


def test_starting_a_uid_that_is_neither_a_seat_nor_an_advisor_is_refused(
    client: TestClient,
) -> None:
    created = boot(client)
    game_id = created["game_id"]
    response = client.post(
        f"/api/lobby/games/{game_id}/ai-seat/start",
        json={"advisor_uid": "not-a-credential"},
        params={"uid": created["seat_uids"]["you"]},
    )
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# 7. cleanup
# ---------------------------------------------------------------------------


def test_end_game_releases_the_advisor_uid(
    client: TestClient, lobby_sessions: tuple, fresh_registry: ai_seat.AiSeatRegistry
) -> None:
    created = boot(client)
    game_id, uid = created["game_id"], created["advisor_uids"]["you"]
    assert fresh_registry.status(uid) is not None
    ended = client.delete(
        f"/api/lobby/games/{game_id}", params={"uid": created["seat_uids"]["you"]}
    )
    assert ended.status_code == 200, ended.text
    body = ended.json()
    assert body["advisors_invalidated"] == 1
    released = {entry["player"]: entry for entry in body["ai_seats_released"]}
    assert released["you"]["role"] == "advisor"
    # The registry has forgotten it: no stale status can be polled back out
    # of a finished game.
    assert fresh_registry.status(uid) is None
    assert store.advisor_uids(game_id) == {}


def test_deleting_the_game_outright_releases_the_advisor_uid_too(
    client: TestClient, lobby_sessions: tuple, fresh_registry: ai_seat.AiSeatRegistry
) -> None:
    """`DELETE /api/games/{id}` ends a game just as End game does: both routes
    go through `lobby.reset_game`, so no buddy keeps answering
    `registry.status` for a game that no longer exists."""
    created = boot(client)
    game_id, uid = created["game_id"], created["advisor_uids"]["you"]
    assert fresh_registry.status(uid) is not None
    deleted = client.delete(f"/api/games/{game_id}", params={"key": created["admin_key"]})
    assert deleted.status_code == 200, deleted.text
    assert fresh_registry.status(uid) is None, (
        "the registry still answers for an advisor of a deleted game"
    )
    assert store.advisor_uids(game_id) == {}


def test_a_game_created_with_the_lobbys_seat_entries_registers_an_advisor(
    client: TestClient,
) -> None:
    """`lobby_model.js`'s `seatEntry` (the debug lobby's; the real lobby builds
    its body in `web/src/lobby/api.ts`, which this does not run) builds each
    seat of the create body, the buddy toggled on, and those exact entries are
    what the server gets. It must mint an advisor for the human, holding the
    server's fixed default settings (2026-09-19: no model field is sent), and
    nothing under the name-keyed agent map."""
    players = run_module(
        "lobby_model.js",
        "seats.map(m.seatEntry)",
        seats=[
            {"username": "you", "decklistText": LEGAL_DECK, "ai": False, "buddy": True},
            {"username": "bot", "decklistText": LEGAL_DECK_B, "ai": True},
        ],
    )
    response = client.post("/api/lobby/games", json={"players": players})
    assert response.status_code == 200, response.text
    created = response.json()
    assert list(created["advisor_uids"]) == ["you"]
    uid = created["advisor_uids"]["you"]
    advisors = store.advisor_uids(created["game_id"])
    assert list(advisors) == [uid]
    assert advisors[uid].player == "you"
    assert advisors[uid].agent == AgentSettings.advisor_default({})
    assert set(store.agent_settings(created["game_id"])) == {"bot"}


def test_a_buddy_with_no_settings_runs_as_the_advisor_default(client: TestClient) -> None:
    created = boot(client)
    uid = created["advisor_uids"]["you"]
    advisor = store.advisor_uids(created["game_id"])[uid]
    assert advisor.agent is not None
    assert advisor.agent.model == "claude-opus-5"
