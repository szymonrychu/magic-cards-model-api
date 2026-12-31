"""Decision replay: does the short answer form play no worse than the JSON?

    uv run python scripts/replay_decisions.py capture --out DIR
    uv run python scripts/replay_decisions.py ask --out DIR      # paid, resumable
    uv run python scripts/replay_decisions.py report --out DIR   # paid judge, resumable

`capture` plays bundled decks in process, both seats driven by `baseline_seat`, and keeps for
each position what a seat tool would answer: `old` (the JSON), `new` (`compact_answer`) and
the legal choices. The baseline never attacks into bad blocks, activates or holds instants, so
a game or two played by a Sonnet seat (the same snapshot called between its tool calls) would
add messier boards; not built, since it costs a paid game per deck pair.

`ask` and `report` call `claude -p` on the session's own login. `--max-usd` bounds the total
cost the CLI reported for this directory, over all runs and both commands.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import random
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

SYSTEM = (
    "You play one seat of a Magic: The Gathering game. You are given the answer of a game tool "
    "as your view of the position. Choose the one best move for your seat now. Reply with only "
    "one JSON object, no prose, using ids exactly as given:\n"
    'priority: {"kind": <action kind, e.g. "pass_priority", "play_land", "cast">, "card": <id>, '
    '"ability": <index>, "face": <spell face>, "targets": [<id or player name>]} '
    "(leave out what does not apply)\n"
    'attack: {"kind": "declare_attackers", "attackers": '
    '[{"card": <id>, "defender": <name or id>}]}\n'
    'block: {"kind": "declare_blockers", "blocks": [{"blocker": <id>, "blocked": <attacker id>}]}\n'
    'pending decision: {"kind": "answer_decision", "value": <true/false, a number, one id or '
    "option, or a list of them, as the decision asks>}"
)
JUDGE = (
    "You judge two moves for one Magic: The Gathering position. Reply with only "
    '{"better": "A"}, {"better": "B"} or {"better": "tie"}.'
)
CATEGORIES = ("main", "attack", "block", "response", "decision", "late")
LATE_TURN = 7
DECKS = (
    ("boros_energy", "dimir_control"),
    ("affinity", "eldrazi_tron"),
    ("boros_aggro", "45c_aggro"),
    ("golgari_necrodominance", "boros_ponza"),
    ("orzhov_martyr", "cutter_affinity"),
    ("rakdos_delirium", "esper_blink"),
)
LIMIT_TEXT = re.compile(r"usage limit|hit your .{0,20}limit|limit reached|rate.?limit", re.I)

# --- the legality check and the reply ---------------------------------------


def parse_reply(text: str) -> dict[str, Any] | None:
    """The last JSON object with a `kind` or `better` in the reply."""
    found = None
    decoder, at = json.JSONDecoder(), text.find("{")
    while at >= 0:
        try:
            value, end = decoder.raw_decode(text, at)
        except ValueError:
            end = at + 1
        else:
            if isinstance(value, dict) and ({"kind", "better"} & value.keys()):
                found = value
        at = text.find("{", end)
    return found


def _ids(value: Any) -> list[str] | None:
    value = [] if value is None else value if isinstance(value, list) else [value]
    return [str(v) for v in value] if all(isinstance(v, str | int) for v in value) else None


def _decision_legal(d: dict[str, Any], value: Any) -> bool:
    field, amount = d.get("field"), d.get("amount") or 0
    if field == "accept":
        return isinstance(value, bool)
    if field and field.endswith("amount"):
        return isinstance(value, int) and 0 <= value <= amount
    chosen = _ids(value)
    if chosen is None or len(set(chosen)) != len(chosen):
        return False
    cards = d.get("cards") or []
    if field == "order":
        return sorted(chosen) == sorted(cards)
    if field == "targets":
        high = d.get("maximum") or len(chosen)
        return d.get("minimum", 0) <= len(chosen) <= high and set(chosen) <= set(d["targets"])
    if field in ("card_ids", "moved"):
        exact = field == "card_ids" and d.get("exact") and amount
        fits = len(chosen) == amount if exact else not amount or len(chosen) <= amount
        return fits and set(chosen) <= set(cards)
    pool = set(d.get("options") or []) | set(cards) | set(d.get("targets") or [])
    return bool(chosen) and (not pool or set(chosen) <= pool)


def is_legal(legal: dict[str, Any], reply: dict[str, Any] | None) -> bool:
    """Whether `reply` is one of the choices the position offers. Structural only: combat
    restrictions and requirements beyond who may attack or block are not judged."""
    if reply is None:
        return False
    mode, kind = legal["mode"], reply.get("kind")
    if mode == "decision":
        return kind == "answer_decision" and _decision_legal(legal, reply.get("value"))
    if mode in ("attack", "block"):
        attack = mode == "attack"
        pairs = reply.get("attackers" if attack else "blocks")
        who, to = ("card", "defender") if attack else ("blocker", "blocked")
        expected = "declare_attackers" if attack else "declare_blockers"
        if kind != expected or not isinstance(pairs, list):
            return False
        if not all(isinstance(p, dict) for p in pairs):
            return False
        chosen = [str(p.get(who)) for p in pairs]
        return len(set(chosen)) == len(chosen) and all(
            str(p.get(who)) in legal["own"] and str(p.get(to)) in legal["against"] for p in pairs
        )
    targets = _ids(reply.get("targets"))
    for row in legal["actions"]:
        if row["kind"] != kind or (row.get("card") and row["card"] != reply.get("card")):
            continue
        if row.get("ability") is not None and reply.get("ability") != row["ability"]:
            continue
        if reply.get("face") and row.get("face") != reply["face"]:
            continue
        if targets is None or len(targets) < row.get("minimum", 0):
            continue
        if row.get("targets") is None or set(targets) <= set(row["targets"]):
            return True
    return False


def canonical(reply: dict[str, Any] | None, names: dict[str, str]) -> str:
    """The reply as a comparable string: card ids as names (copies are one move), lists
    sorted except a stacking order."""
    if reply is None:
        return "unreadable"

    def norm(value: Any, key: str) -> Any:
        if isinstance(value, dict):
            return {k: norm(v, k) for k, v in value.items() if v not in (None, [], "")}
        if isinstance(value, list):
            out = [norm(v, key) for v in value]
            return out if key == "order" else sorted(out, key=json.dumps)
        return names.get(value, value) if isinstance(value, str) else value

    ordered = str(reply.get("kind")) == "answer_decision" and names.get("_field") == "order"
    if ordered:
        reply = {"kind": reply["kind"], "order": reply.get("value")}
    return json.dumps(norm(reply, ""), sort_keys=True)


# --- capture ----------------------------------------------------------------


def legal_of(
    state: dict[str, Any], player: str, rows: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """The choices of the seat whose move it is, or None when there is nothing to choose."""
    from magic_cards_model_api.seatkit import held_by_sickness

    board = state.get("battlefield") or []
    others = [p["username"] for p in state["players"] if p["username"] != player]
    pending = state.get("pending_decision")
    creatures = [
        c
        for c in board
        if c.get("controller") == player
        and "Creature" in c.get("type_line", "")
        and not c.get("tapped")
    ]
    if pending:
        kind = pending.get("kind")
        if kind == "declare_attackers":
            own = [c["id"] for c in creatures if not held_by_sickness(c)]
            walkers = [
                c["id"]
                for c in board
                if c.get("controller") != player and "Planeswalker" in c.get("type_line", "")
            ]
            return {"mode": "attack", "own": own, "against": others + walkers} if own else None
        if kind == "declare_blockers":
            own = [c["id"] for c in creatures]
            coming = [a["attacker"] for a in (state.get("combat") or {}).get("attacks") or []]
            return {"mode": "block", "own": own, "against": coming} if own and coming else None

        def tokens(key: str) -> list[str]:
            return [str(v).split(" ", 1)[0] for v in pending.get(key) or []]

        return {
            "mode": "decision",
            "field": pending.get("answer_field"),
            "amount": pending.get("amount"),
            "exact": pending.get("exact"),
            "cards": tokens("cards"),
            "targets": [str(ref["id"]) for ref in pending.get("targets") or []],
            "options": [str(v) for v in pending.get("options") or []],
            "minimum": pending.get("target_minimum") or 0,
            "maximum": pending.get("target_maximum"),
        }
    actions = []
    for row in rows:
        if row["kind"] == "concede" or row.get("affordable") == "no":
            continue
        slots = row.get("target_slots") or []
        offered = (row.get("targets") or {}).get("slots")
        targets = None
        if offered:
            targets = [
                line.rsplit(" (player)", 1)[0].split(" ", 1)[0]
                for slot in offered
                for line in slot.get("candidates") or []
            ]
        actions.append(
            {
                "kind": row["kind"],
                "card": row.get("card_id"),
                "ability": row.get("ability_index"),
                "face": row.get("spell_face"),
                "targets": targets,
                "minimum": sum(s.get("minimum") or 0 for s in slots),
            }
        )
    real = [a for a in actions if a["kind"] not in ("pass_priority", "advance", "activate_mana")]
    return {"mode": "priority", "actions": actions} if real else None


def category(state: dict[str, Any], player: str, legal: dict[str, Any]) -> str | None:
    if legal["mode"] != "priority":
        return legal["mode"]
    stack = state.get("stack") or []
    if stack:
        return "response" if stack[-1].get("controller") != player else None
    if state.get("turn_number", 0) >= LATE_TURN and len(state.get("battlefield") or []) >= 10:
        return "late"
    return "main" if str(state.get("step", "")).endswith("main") else None


def trim(rows: list[dict[str, Any]], size: int) -> list[dict[str, Any]]:
    """`size` rows taken from the categories in turn, so that a rare one stays whole."""
    seen: Counter[str] = Counter()
    turns = []
    for row in rows:
        turns.append(seen[row["category"]])
        seen[row["category"]] += 1
    order = sorted(range(len(rows)), key=lambda i: turns[i])[:size]
    return [rows[i] for i in sorted(order)]


def play_game(
    number: int, per_game: int, steps: int, seconds: float
) -> tuple[list[dict[str, Any]], str]:
    """One game's positions, at most `per_game` of each category, and a line about it."""
    import logging

    import httpx
    from fastapi.testclient import TestClient

    from magic_cards_model_api import baseline_seat, compact_answer, seatkit, serve
    from magic_cards_model_api.api_client import HttpSeatApiClient
    from magic_cards_model_api.main import app
    from magic_cards_model_api.mcp import _compact_actions, build_server

    logging.disable(logging.CRITICAL)
    client = TestClient(app)
    httpx.Client = lambda *a, **k: TestClient(app)  # the MCP tools' own calls, in process
    a, b = DECKS[number % len(DECKS)]
    match = f"alice=decks/{a}.txt,bob=decks/{b}.txt,seed={number + 1}"
    rows_out: list[dict[str, Any]] = []
    taken: Counter[str] = Counter()
    state: dict[str, Any] = {}
    stopped = ""
    try:
        (boot,) = serve.setup_all(serve.parse_args(["--match", match]))
        seats = seatkit.Seats(api="http://testserver", game_id=boot.game_id)
        server = build_server(seats)
        players = [
            baseline_seat.BaselineSeat(HttpSeatApiClient(http=client), boot.game_id, n, u)
            for n, u in boot.seat_uids.items()
        ]
        idle = 0
        deadline = time.monotonic() + seconds
        for _ in range(steps):
            acted = False
            for p in players:
                state = p.client.game_state(p.game_id, p.uid)
                if state.get("winner") or state.get("drawn"):
                    break
                mine = baseline_seat.has_turn(state, p.player) and not state.get("pregame")
                if mine:
                    rows = p.client.legal_actions(p.game_id, p.player, p.uid, candidates=True)
                    legal = legal_of(state, p.player, rows)
                    kind = legal and category(state, p.player, legal)
                    if kind and taken[kind] < per_game:
                        tool = (
                            "battlefield_state"
                            if legal["mode"] != "priority"
                            else "wait_for_priority"
                        )
                        # Before the call, which offers the card texts: each position is
                        # rendered as to a seat that has read nothing.
                        compact_answer.forget(p.uid)
                        result = asyncio.run(server.call_tool(tool, {"player_uid": p.uid}))
                        payload = json.loads(result.content[0].text)
                        if legal["mode"] == "priority":
                            payload["available_actions"] = _compact_actions(
                                seatkit.available_actions(seats.seat_for(p.uid), payload)
                            )
                        old = json.dumps(payload)
                        names = {c["id"]: c["name"] for c in state.get("battlefield", [])}
                        names |= compact_answer._visible_names(p.uid)[1]
                        if legal["mode"] == "decision":
                            names["_field"] = legal["field"]
                        rows_out.append(
                            {
                                "id": f"g{number}-{len(rows_out)}",
                                "category": kind,
                                "decks": [a, b],
                                "old": old,
                                "new": compact_answer.render(tool, p.uid, old),
                                "legal": legal,
                                "names": names,
                            }
                        )
                        taken[kind] += 1
                        state = p.client.game_state(p.game_id, p.uid)
                p.step(state)
                acted |= p.advanced
            idle = 0 if acted else idle + 1
            if state.get("winner") or state.get("drawn") or idle > 20:
                break
            if state.get("turn_number", 0) > 16 or time.monotonic() > deadline:
                break
    except Exception as exc:  # one broken matchup must not lose the others
        stopped = f", stopped: {type(exc).__name__}: {exc}"
    turn, board = state.get("turn_number"), len(state.get("battlefield") or [])
    summary = f"game {number} {a}/{b} (turn {turn}, {board} permanents{stopped}): {dict(taken)}"
    return rows_out, summary


def capture(args: argparse.Namespace) -> None:
    path = args.out / "positions.jsonl"
    found: list[dict[str, Any]] = []
    kept: list[dict[str, Any]] = []
    # A process a game: the app and its store are module globals.
    with ProcessPoolExecutor(args.jobs, max_tasks_per_child=1) as pool:
        games = [
            pool.submit(play_game, n, args.per_game, args.steps, args.game_seconds)
            for n in range(args.games)
        ]
        for game in as_completed(games):
            rows, summary = game.result()
            found += rows
            # Written after every game, so that a capture cut short still leaves positions.
            mixed = sorted(found, key=lambda r: r["id"])
            random.Random(0).shuffle(mixed)  # so that `--limit` and the trim mix the games
            kept = trim(mixed, args.positions)
            path.write_text("".join(json.dumps(r) + "\n" for r in kept))
            print(summary, flush=True)
    print(f"{len(kept)} positions {dict(Counter(r['category'] for r in kept))} -> {path}")


# --- paid calls --------------------------------------------------------------


class UsageLimit(Exception):
    pass


Caller = Callable[[str, str, str, str], tuple[str, float]]  # system, prompt, model, effort


def claude_caller(system: str, prompt: str, model: str, effort: str) -> tuple[str, float]:
    """One `claude -p` call with no tools, settings, MCP servers or CLAUDE.md."""
    command = ["claude", "-p", "--model", model, "--effort", effort, "--system-prompt", system]
    command += ["--tools", "", "--safe-mode", "--strict-mcp-config", "--setting-sources", ""]
    command += ["--disable-slash-commands", "--no-session-persistence", "--output-format", "json"]
    with tempfile.TemporaryDirectory() as empty:
        done = subprocess.run(
            command,
            input=prompt,
            capture_output=True,
            text=True,
            cwd=empty,
            timeout=600,
            env=os.environ | {"DISABLE_PROMPT_CACHING": "1"},  # every prompt is new
        )
    try:
        answer = json.loads(done.stdout)
    except ValueError:
        answer = {"is_error": True, "result": done.stdout + done.stderr}
    if answer.get("is_error") or done.returncode:
        text = str(answer.get("result"))[:300]
        if answer.get("api_error_status") == 429 or LIMIT_TEXT.search(text):
            raise UsageLimit(text)
        raise RuntimeError(text)
    return str(answer.get("result")), float(answer.get("total_cost_usd") or 0)


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def spent(out: Path) -> float:
    return sum(
        r.get("cost", 0) for n in ("answers", "judge") for r in read_jsonl(out / f"{n}.jsonl")
    )


def run_jobs(
    out: Path,
    name: str,
    jobs: list[tuple[dict[str, Any], str, str, str, str]],
    caller: Caller,
    max_usd: float,
    workers: int = 1,
) -> str:
    """Run `(key, system, prompt, model, effort)` jobs not yet in `name`.jsonl, appending
    each. Answers why it stopped: done, budget, usage limit or errors."""
    path = out / f"{name}.jsonl"
    done = {json.dumps(r["key"], sort_keys=True) for r in read_jsonl(path) if "reply" in r}
    todo = [j for j in jobs if json.dumps(j[0], sort_keys=True) not in done]
    total, dearest, failures, stopped = spent(out), 0.0, 0, "done"

    def one(job: tuple[dict[str, Any], str, str, str, str]) -> dict[str, Any]:
        key, *call = job
        try:
            reply, cost = caller(*call)
        except UsageLimit as exc:
            return {"limit": str(exc)}
        except Exception as exc:
            return {"key": key, "error": str(exc)[:300]}
        return {"key": key, "reply": reply, "cost": cost}

    with path.open("a") as sink, ThreadPoolExecutor(workers) as pool:
        for start in range(0, len(todo), workers):
            batch = todo[start : start + workers]
            if total + dearest * len(batch) >= max_usd:
                stopped = f"budget: spent ${total:.2f} of ${max_usd:.2f}"
                break
            for row in pool.map(one, batch):
                if "limit" in row:
                    stopped = f"usage limit: {row['limit']}"
                    continue
                failures = failures + 1 if "error" in row else 0
                total += row.get("cost", 0)
                dearest = max(dearest, row.get("cost", 0))
                sink.write(json.dumps(row) + "\n")
            sink.flush()
            if stopped != "done":
                break
            if failures >= 3:
                stopped = f"errors: {row.get('error')}"
                break
    return stopped


def ask(args: argparse.Namespace, caller: Caller = claude_caller) -> None:
    positions = read_jsonl(args.out / "positions.jsonl")[: args.limit]
    jobs = [
        (
            {"id": p["id"], "form": form, "try": n, "model": args.model, "effort": args.effort},
            SYSTEM,
            p[form],
            args.model,
            args.effort,
        )
        for p in positions
        for n in range(args.tries)
        for form in args.forms.split(",")
    ]
    why = run_jobs(args.out, "answers", jobs, caller, args.max_usd, args.jobs)
    rows = [r for r in read_jsonl(args.out / "answers.jsonl") if "reply" in r]
    cost = sum(r["cost"] for r in rows) / max(len(rows), 1)
    print(f"stopped: {why}; {len(rows)} answers, ${cost:.4f} each, spent ${spent(args.out):.2f}")


# --- report ------------------------------------------------------------------


def sign_test(old_wins: int, new_wins: int) -> float:
    """One-sided p of at least `old_wins` out of the decided pairs by chance."""
    n = old_wins + new_wins
    return sum(math.comb(n, k) for k in range(old_wins, n + 1)) / 2**n


def mean(values: list[float]) -> float:
    return 100 * sum(values) / len(values) if values else 0.0


def numbers(
    positions: list[dict[str, Any]], answers: list[dict[str, Any]], args: argparse.Namespace
) -> tuple[dict[str, float], list[tuple[dict[str, Any], str, str]]]:
    """The shares in percent, and the (position, old move, new move) pairs that differ."""
    arms = {"old": (args.old_model, args.old_effort), "new": (args.model, args.effort)}
    got: dict[tuple[str, str], list[str]] = {}
    for row in answers:
        key = row.get("key", {})
        if "reply" in row and arms.get(key.get("form")) == (key["model"], key["effort"]):
            got.setdefault((key["id"], key["form"]), []).append(row["reply"])
    legal: dict[str, list[float]] = {"old": [], "new": []}
    pairwise: dict[str, list[float]] = {"old": [], "new": []}
    majority: list[float] = []
    differing = []
    for p in positions:
        old, new = got.get((p["id"], "old"), []), got.get((p["id"], "new"), [])
        if min(len(old), len(new)) < args.tries or len(old) < 2:  # incomplete
            continue
        moves = {}
        for form, replies in (("old", old), ("new", new)):
            parsed = [parse_reply(r) for r in replies]
            ok = [is_legal(p["legal"], r) for r in parsed]
            legal[form] += ok
            moves[form] = [
                canonical(r, p["names"]) if fine else "illegal"
                for r, fine in zip(parsed, ok, strict=True)
            ]
        o, n = moves["old"], moves["new"]
        # Per position, so that each weighs the same whatever its number of tries.
        same = [a == b != "illegal" for i, a in enumerate(o) for b in o[i + 1 :]]
        pairwise["old"].append(sum(same) / len(same))
        pairwise["new"].append(sum(a == b != "illegal" for a in n for b in o) / len(n) / len(o))
        top, count = Counter(o).most_common(1)[0]
        if count * 2 > len(o):
            majority.append(sum(m == top for m in n) / len(n))
        other = Counter(n).most_common(1)[0][0]
        if other != top:
            differing.append((p, top, other))
    return {
        "positions": len(pairwise["new"]),
        "legal_old": mean(legal["old"]),
        "legal_new": mean(legal["new"]),
        "agree_old_old": mean(pairwise["old"]),
        "agree_new_old": mean(pairwise["new"]),
        "agree_new_majority": mean(majority),
        "differing": len(differing),
    }, differing


def report(args: argparse.Namespace, caller: Caller = claude_caller) -> None:
    positions = read_jsonl(args.out / "positions.jsonl")
    shares, differing = numbers(positions, read_jsonl(args.out / "answers.jsonl"), args)
    jobs, order = [], {}
    for p, old, new in differing:
        first = random.Random(p["id"]).choice(("old", "new"))
        a, b = (old, new) if first == "old" else (new, old)
        cards = json.dumps({k: v for k, v in p["names"].items() if k != "_field"})
        prompt = f"Position:\n{p['old']}\n\nMove A: {a}\nMove B: {b}\n(cards: {cards})"
        key = {"id": p["id"], "model": args.model, "effort": args.effort, "pair": [old, new]}
        order[json.dumps(key, sort_keys=True)] = first
        jobs.append((key, JUDGE, prompt, args.judge_model, "high"))
    why = run_jobs(args.out, "judge", jobs, caller, args.max_usd, args.jobs)
    wins: Counter[str] = Counter()
    for row in read_jsonl(args.out / "judge.jsonl"):
        first = order.get(json.dumps(row.get("key"), sort_keys=True))
        verdict = (parse_reply(row.get("reply", "")) or {}).get("better")
        if first and verdict in ("A", "B", "tie"):
            second = "new" if first == "old" else "old"
            wins["tie" if verdict == "tie" else first if verdict == "A" else second] += 1
    judged, p_old = sum(wins.values()), sign_test(wins["old"], wins["new"])
    for key, value in shares.items():
        print(f"{key}: {value:.1f}" if isinstance(value, float) else f"{key}: {value}")
    print(f"judge ({why}): old {wins['old']}, new {wins['new']}, tie {wins['tie']}; p={p_old:.3f}")
    checks = {
        "legal share not lower by more than 1 point": shares["legal_new"]
        >= shares["legal_old"] - 1,
        "agreement not below old-vs-old by more than 5 points": shares["agree_new_old"]
        >= shares["agree_old_old"] - 5,
        "judge does not prefer old significantly (p >= 0.05)": p_old >= 0.05,
    }
    for text, ok in checks.items():
        print(f"{'ok  ' if ok else 'FAIL'} {text}")
    complete = shares["positions"] == len(positions) > 0 and judged == len(differing)
    print("PASS" if all(checks.values()) and complete else "FAIL" if complete else "INCOMPLETE")
    print("note: every position's new form was rendered with a fresh memory (all card texts).")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("capture", "ask", "report"))
    parser.add_argument("--out", type=Path, required=True, help="scratch directory, not the repo")
    parser.add_argument("--positions", type=int, default=150)
    parser.add_argument("--games", type=int, default=12, help="games capture plays")
    parser.add_argument("--per-game", type=int, default=4, help="per category and game")
    parser.add_argument("--steps", type=int, default=1500, help="rounds per game at most")
    parser.add_argument("--game-seconds", type=float, default=600.0, help="capture: bound per game")
    parser.add_argument("--model", default="sonnet", help="model of ask, and of the new arm")
    parser.add_argument("--effort", default="high", help="effort of ask, and of the new arm")
    parser.add_argument("--old-model", default="sonnet", help="report: the old arm")
    parser.add_argument("--old-effort", default="high", help="report: the old arm")
    parser.add_argument("--judge-model", default="sonnet")
    parser.add_argument("--forms", default="old,new")
    parser.add_argument("--tries", type=int, default=3)
    parser.add_argument("--limit", type=int, default=None, help="ask: only the first N positions")
    parser.add_argument("--jobs", type=int, default=4, help="calls or games at once")
    parser.add_argument("--max-usd", type=float, default=45.0)
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    {"capture": capture, "ask": ask, "report": report}[args.command](args)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    main()
