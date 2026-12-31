"""The pure parts of `scripts/replay_decisions.py`, with a fake model caller."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from scripts import replay_decisions as replay

PRIORITY: dict[str, Any] = {
    "mode": "priority",
    "actions": [
        {"kind": "pass_priority", "targets": None, "minimum": 0},
        {"kind": "cast", "card": "c1", "targets": ["c2", "bob"], "minimum": 1},
    ],
}


def test_the_last_json_object_of_a_reply_is_read() -> None:
    text = 'I see {"a": 1}.\n```json\n{"kind": "pass_priority"}\n```'
    assert replay.parse_reply(text) == {"kind": "pass_priority"}
    assert replay.parse_reply("pass") is None


def test_legality() -> None:
    def legal(position: dict[str, Any], **reply: Any) -> bool:
        return replay.is_legal(position, reply)

    assert legal(PRIORITY, kind="pass_priority")
    assert legal(PRIORITY, kind="cast", card="c1", targets=["bob"])
    assert not legal(PRIORITY, kind="cast", card="c1")
    assert not legal(PRIORITY, kind="cast", card="c1", targets=["c9"])
    assert not legal(PRIORITY, kind="cast", card="c9", targets=["bob"])
    attack = {"mode": "attack", "own": ["a"], "against": ["bob"]}
    one = {"card": "a", "defender": "bob"}
    assert legal(attack, kind="declare_attackers", attackers=[one])
    assert legal(attack, kind="declare_attackers", attackers=[])
    assert not legal(attack, kind="declare_attackers", attackers=[one, one])
    block = {"mode": "block", "own": ["b"], "against": ["a"]}
    assert legal(block, kind="declare_blockers", blocks=[{"blocker": "b", "blocked": "a"}])
    assert not legal(block, kind="declare_blockers", blocks=[{"blocker": "a", "blocked": "a"}])
    decision = {"mode": "decision", "field": "card_ids", "amount": 1, "exact": True}
    decision["cards"] = ["x", "y"]
    assert legal(decision, kind="answer_decision", value="x")
    assert not legal(decision, kind="answer_decision", value=["x", "y"])
    energy = {"mode": "decision", "field": "energy_amount", "amount": 3}
    assert legal(energy, kind="answer_decision", value=2)
    assert not legal(energy, kind="answer_decision", value=4)


def test_the_targets_of_a_target_decision_are_their_ids() -> None:
    pending = {"kind": "choose_targets", "answer_field": "targets", "target_minimum": 1}
    pending["targets"] = [{"id": "c1", "kind": "permanent"}, {"id": "bob", "kind": "player"}]
    state = {"players": [{"username": "alice"}, {"username": "bob"}], "pending_decision": pending}
    legal = replay.legal_of(state, "alice", [])
    assert legal and legal["targets"] == ["c1", "bob"]
    assert replay.is_legal(legal, {"kind": "answer_decision", "value": ["bob"]})


def test_copies_of_a_card_and_order_of_a_list_are_one_move() -> None:
    names = {"a": "Mountain", "b": "Mountain"}
    first = replay.canonical({"kind": "play_land", "card": "a", "targets": []}, names)
    assert first == replay.canonical({"card": "b", "kind": "play_land"}, names)


def positions(*ids: str) -> list[dict[str, Any]]:
    return [{"id": i, "old": "{}", "new": "t", "legal": PRIORITY, "names": {}} for i in ids]


def arguments(out: Path, **more: Any) -> argparse.Namespace:
    values = dict(out=out, model="sonnet", effort="high", old_model="sonnet", old_effort="high")
    values |= dict(judge_model="sonnet", forms="old,new", tries=3, limit=None, jobs=2)
    return argparse.Namespace(**values | {"max_usd": 45.0} | more)


def test_ask_resumes_and_stops_at_the_budget(tmp_path: Path) -> None:
    (tmp_path / "positions.jsonl").write_text(json.dumps(positions("p")[0]) + "\n")
    calls: list[str] = []

    def caller(system: str, prompt: str, model: str, effort: str) -> tuple[str, float]:
        calls.append(prompt)
        return '{"kind": "pass_priority"}', 1.0

    replay.ask(arguments(tmp_path, max_usd=3.0), caller)
    assert len(calls) == 2  # a third batch of two would pass 3 dollars
    replay.ask(arguments(tmp_path), caller)
    assert len(calls) == 6
    replay.ask(arguments(tmp_path), caller)
    assert len(calls) == 6


def test_a_usage_limit_is_not_an_answer(tmp_path: Path) -> None:
    def caller(*_: str) -> tuple[str, float]:
        raise replay.UsageLimit("usage limit reached")

    jobs = [({"id": n}, "s", "p", "m", "high") for n in range(3)]
    assert replay.run_jobs(tmp_path, "answers", jobs, caller, 45).startswith("usage limit")
    assert replay.read_jsonl(tmp_path / "answers.jsonl") == []


def test_report_numbers(tmp_path: Path) -> None:
    passes, cast = '{"kind": "pass_priority"}', '{"kind": "cast", "card": "c1", "targets": ["bob"]}'
    replies = {("p", "old"): [passes] * 3, ("p", "new"): [cast, cast, "no"]}
    replies |= {("q", "old"): [passes, passes, cast], ("q", "new"): [passes] * 3}
    answers = [
        {
            "key": {"id": i, "form": f, "try": n, "model": "sonnet", "effort": "high"},
            "reply": reply,
        }
        for (i, f), all_three in replies.items()
        for n, reply in enumerate(all_three)
    ]
    shares, differing = replay.numbers(positions("p", "q"), answers, arguments(tmp_path))
    assert shares["positions"] == 2 and shares["differing"] == 1
    assert shares["legal_old"] == 100 and round(shares["legal_new"], 1) == 83.3
    assert round(shares["agree_old_old"], 1) == 66.7
    assert round(shares["agree_new_old"], 1) == 33.3
    assert shares["agree_new_majority"] == 50
    assert [p["id"] for p, _, _ in differing] == ["p"]
    short, _ = replay.numbers(positions("p", "q"), answers[:-1], arguments(tmp_path))
    assert short["positions"] == 1  # q lacks one reply of its new arm
    assert replay.sign_test(5, 0) == 1 / 32 and replay.sign_test(0, 0) == 1


def test_trim_keeps_the_rare_category() -> None:
    rows = [{"category": c} for c in ("main", "main", "main", "block")]
    assert [r["category"] for r in replay.trim(rows, 2)] == ["main", "block"]
