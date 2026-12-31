"""A seat tool's JSON answer as short text, for the model that reads it.

Only the seat server calls this (`seat_mcp`), after every reader of the JSON has had it.
A key with no rule here is printed as JSON, so nothing is dropped by being unknown. What is
left out on purpose: empty values, image links, rule numbers, fixed explanation texts and
what a printed line already says.

A seat is told a log entry and a card text once: what it was told is remembered here, in
process, until `forget`. `battlefield_state` says everything again, which is how a model
that lost its context gets it back.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from typing import Any

from .seatkit import held_by_sickness
from .store import store

#: Keys that say nothing a player acts on, wherever they stand.
_NOISE = ("image", "small_image", "art_crop", "ts", "rule")
_EMPTY = (None, [], {}, "")
#: Printed whole: the model passes these back.
_VERBATIM = ("resume", "script_exit")
#: Flags whose `false` is the ordinary case; any other `false` is printed.
_USUALLY_FALSE = ("needs_x", "attackers_requested", "blockers_requested", "drawn")
#: An answer with one of these is about the board; any other one prints key by key.
_BOARD = ("board", "step", "turn_number")


def _clean(value: Any) -> Any:
    if isinstance(value, dict):
        out = {k: _clean(v) for k, v in value.items() if k not in _NOISE}
        return {k: v for k, v in out.items() if v not in _EMPTY}
    return [_clean(v) for v in value] if isinstance(value, list) else value


def _json(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def _rest(entry: dict[str, Any]) -> list[str]:
    """`key=value` for everything no rule took out of `entry`."""
    return [
        f"{k}={v if isinstance(v, str) else _json(v)}"
        for k, v in _clean(entry).items()
        if not (v is False and k in _USUALLY_FALSE)
    ]


def _take(entry: dict[str, Any], *keys: str) -> list[Any]:
    return [entry.pop(key, None) for key in keys]


def _flat(text: str) -> str:
    return text.replace("\n", " / ")


def _visible_names(uid: str) -> tuple[str | None, dict[str, str]]:
    """The caller's player name, and card names by id out of what that player sees: an
    action answer names hand cards by id only."""
    from .app import find_seat

    try:
        seat = find_seat(uid)
    except KeyError:
        return None, {}
    game, me = store.get(seat["game_id"]), seat["player"]
    if game is None:
        return me, {}
    cards = [c for zone in game.shared_zones.values() for c in zone]
    cards += [c for p in game.players for c in p.graveyard]
    cards += [c for p in game.players if p.username == me for c in p.hand]
    names = {
        str(c.id): c.name
        for c in cards
        if hasattr(c, "card") and (c.face_up or c.zone.value == "hand")
    }
    return me, names


def _words(text: str | None, faces: list[Any] | None) -> str:
    """A card's rules text, its faces' included, as printed."""
    parts = ["| " + _flat(text)] if text else []
    for face in faces or []:
        f = dict(face)
        face_text = f.pop("oracle_text", None)
        if face_text == text:
            face_text = None
        parts.append("| face: " + " ".join(_rest(f) + [_flat(face_text or "")]))
    return " ".join(parts)


def _texts(value: Any) -> list[tuple[str, str]]:
    """(name, rules text) of every card anywhere in `value`."""
    if isinstance(value, dict):
        name = value.get("name") or value.get("card_name")
        if name and (words := _words(value.get("oracle_text"), value.get("faces"))):
            return [(name, words)]
        value = list(value.values())
    return [t for v in value for t in _texts(v)] if isinstance(value, list) else []


@dataclass
class _Seen:
    """What one seat has been told."""

    texts: set[int] = field(default_factory=set)  # hashes of (name, rules text)
    seq: int = 0  # the last log entry printed
    total: int = 0  # how long the log was then
    offered: list[tuple[str, str]] = field(default_factory=list)  # for the next answer


_SEEN: dict[str, _Seen] = {}


def offer(uid: str, state: dict[str, Any]) -> None:
    """The cards `uid` sees, before the answer is cut down; `state` is that seat's view."""
    _SEEN.setdefault(uid, _Seen()).offered = _texts(state)


def forget(uid: str) -> None:
    _SEEN.pop(uid, None)


class _Answer:
    def __init__(self, me: str | None, names: dict[str, str], seen: _Seen) -> None:
        self.me, self.names, self.seen = me, names, seen
        self.shown: set[str] = set()  # ids that have their own line with a name
        self.out: list[str] = []

    def add(self, *parts: Any) -> None:
        self.out.append(" ".join(str(p) for p in parts if p not in _EMPTY))

    # cards

    def unseen(self, name: str, words: str) -> bool:
        """Whether `words` are still to be said, once for all copies of a card."""
        key = hash((name, words))
        new = bool(words) and key not in self.seen.texts
        self.seen.texts.add(key)
        return new

    def card_texts(self, texts: list[tuple[str, str]]) -> None:
        for name, words in texts:
            if self.unseen(name, words):
                self.add("card_text", name, words)

    def card(self, view: dict[str, Any], side: str = "", note: str = "") -> None:
        v = dict(view)
        cid, name, printed, cost, type_line, text = _take(
            v, "id", "name", "card_name", "mana_cost", "type_line", "oracle_text"
        )
        sick = view.get("zone") == "battlefield" and held_by_sickness(view)
        power, toughness, tapped, _, counters, damage = _take(
            v, "power", "toughness", "tapped", "summoning_sick", "counters", "damage"
        )
        owner, controller, face_up, host, colors, keywords = _take(
            v, "owner", "controller", "face_up", "attached_to", "colors", "keywords"
        )
        abilities, cast, faces, _, _ = _take(v, "abilities", "cast", "faces", "zone", "mana_value")
        self.shown.add(cid)
        parts = [cid, name, cost, type_line]
        if printed and printed != name:
            parts.append(f"(card {printed})")
        if power is not None or toughness is not None:
            parts.append(f"{power}/{toughness}")
        parts += ["tapped" if tapped else "", "sick" if sick else ""]
        parts += [f"{kind}x{n}" for kind, n in (counters or {}).items()]
        parts.append(f"damage {damage}" if damage else "")
        parts.append("face-down" if face_up is False else "")
        parts += [
            f"{k} {p}" for k, p in (("owner", owner), ("controller", controller)) if p and p != side
        ]
        if host:
            parts.append(f"on {host.get('id')} {host.get('name')}")
        if colors and any(c not in (cost or "") for c in colors):
            parts.append("colors " + "".join(colors))
        if keywords:
            parts.append("[" + ", ".join(keywords) + "]")
        if v.get("target_refs"):
            del v["targets"]  # the same names, without ids
        parts.append(note)
        parts += _rest(v)
        for ability in abilities or []:
            a = dict(ability)
            index, acost, atext, targeting, _, _ = _take(
                a, "index", "cost", "text", "targeting", "loyalty", "is_mana_ability"
            )
            mana = a.pop("mana", None)
            said = atext and atext in (text or "")
            _take(a, "mana_amount", "mana_choice_count", "mana_cost_value")  # derived
            extra = _rest(a)
            if targeting and not targeting.get("understood", True):
                extra.append("targeting not understood")
            parts.append(
                " ".join(
                    [f"{{ab{index}", "mana" if mana else "", acost or ""]
                    + ([] if said else [_flat(atext or "")])
                    + extra
                ).replace("  ", " ")
                + "}"
            )
        if cast:
            c = dict(cast)
            _, x, spell_faces, targeting = _take(
                c, "mana_cost", "needs_x", "spell_faces", "targeting"
            )
            parts.append("needs X" if x else "")
            parts += [
                f"face {f['spell_face']} {f.get('mana_cost')}"
                for f in spell_faces or []
                if f.get("spell_face")  # the unnamed one is the plain cast
            ]
            if targeting and targeting.get("division"):
                parts.append("division=" + _json(targeting["division"]))
            parts += _rest(c)
        words = _words(text, faces)
        if self.unseen(name or printed, words):
            parts.append(words)
        self.add(*parts)

    def cards(self, title: str, views: list[Any], side: str = "") -> None:
        if not views:
            return
        self.add(f"{title}:")
        for view in views:
            if isinstance(view, dict) and "id" in view:
                self.card(view, side)
            else:
                self.add(_json(_clean(view)))

    # the board

    def players(self, players: list[dict[str, Any]]) -> None:
        for player in players:
            p = dict(player)
            name, life, hand, library, lands, allowed = _take(
                p, "username", "life", "hand_count", "library_count", "lands_played",
                "land_allowance",
            )  # fmt: skip
            pool = _clean(p.pop("mana_pool", None) or {})
            turns, _ = _take(p, "own_turns_taken", "graveyard_count")
            for key, usual in (("starting_life", 20), ("maximum_hand_size", 7)):
                if p.get(key) == usual:
                    del p[key]
            if p.get("sideboard_count") == 0:
                del p["sideboard_count"]
            self.add(
                f"{name}{' (you)' if name == self.me else ''}: life {life} hand {hand}"
                f" library {library} lands played {lands}/{allowed} own turns {turns}",
                f"mana={_json(pool)}" if pool else "",
                *_rest(p),
            )

    def combat(self, combat: dict[str, Any]) -> None:
        c = dict(combat)
        attacks, states = _take(c, "attacks", "attack_states")
        for i, attack in enumerate(attacks or []):
            a = dict(attack)
            attacker, defender, blockers = _take(a, "attacker", "defender", "blockers")
            state = dict((states or [])[i]) if i < len(states or []) else {}
            for key in ("attacker", "defender", "blockers"):
                state.pop(key, None)
            self.add(
                f"attack: {attacker} {self.names.get(attacker, '')} -> {defender}",
                "blocked by " + ", ".join(blockers) if blockers else "",
                *_rest(a | state),
            )
        for part in _rest(c):
            self.add("combat", part)

    def stack(self, stack: list[dict[str, Any]]) -> None:
        if not stack:
            return
        self.add("stack (top first):")
        for entry in stack:
            e = dict(entry)
            refs, states, _ = _take(e, "target_refs", "target_states", "targets")
            aimed = []
            for i, ref in enumerate(refs or []):
                state = (states or [])[i] if i < len(states or []) else {}
                gone = "" if state.get("legal", True) else " (no longer legal)"
                aimed.append(f"{ref.get('id', '')} {ref.get('name', '')}{gone}".strip())
            aim = "-> " + ", ".join(aimed) if aimed else ""
            if e.get("kind") == "spell":
                e.pop("kind")
                by = e.get("controller")
                self.card(e, side=by, note=f"by {by} {aim}".strip())
            else:
                self.shown.add(e.get("id"))
                cid, name, text, _, kind = _take(e, "id", "name", "text", "zone", "kind")
                self.add(cid, name, kind, aim, *_rest(e), "|", _flat(text or ""))

    def state(self, s: dict[str, Any]) -> None:
        """Every board key it knows, taken out of `s`."""
        turn, step, taken, active, holder = _take(
            s, "turn_number", "step", "turns_taken", "active_player", "priority_holder"
        )
        first_strike, _, _ = _take(s, "first_strike_damage_step", "phase", "you")
        if step:
            self.add(
                f"turn {turn} {step}{' (first strike)' if first_strike else ''}",
                f"turns taken {taken} active {active} priority {holder}",
            )
        self.players(s.pop("players", None) or [])
        digest = s.pop("battlefield_digest", None)
        if isinstance(digest, dict):
            for side, lines in digest.items():
                self.add(f"battlefield {side}:", "" if lines else "nothing")
                for line in lines:
                    self.shown.add(line.split(" ", 1)[0])
                    self.add(line)
        permanents = s.pop("battlefield", None) or []
        for side in dict.fromkeys(c.get("controller") for c in permanents):
            mine = [c for c in permanents if c.get("controller") == side]
            self.cards(f"battlefield {side}", mine, side)
        self.combat(s.pop("combat", None) or {})
        for zone in ("hands", "graveyards", "libraries", "sideboards"):
            for side, views in (s.pop(zone, None) or {}).items():
                self.cards(f"{zone[:-1]} {side}", views, side)
        self.stack(s.pop("stack", None) or [])
        s.pop("exile_pile", None)  # the same cards as `exile`, which carry the pile
        for zone in ("exile", "command", "phased_out"):
            self.cards(zone, s.pop(zone, None) or [])
        for key in ("known_cards", "play_permissions"):
            for side, known in (s.pop(key, None) or {}).items():
                if cleaned := _clean(known):
                    self.add(f"{key} {side}: {_json(cleaned)}")

    # actions

    def target_slots(self, engine: list[Any], api: dict[str, Any]) -> list[str]:
        """The engine's and the api's candidate lists, merged by slot."""
        a = dict(api)
        slots, understood, more, note = _take(a, "slots", "understood", "more_with", "note")
        slots = slots or []
        parts = []
        for i in range(max(len(engine), len(slots))):
            e = dict(engine[i]) if i < len(engine) else {}
            s = dict(slots[i]) if i < len(slots) else {}
            phrase, low, high = _take(e, "phrase", "minimum", "maximum")
            found = dict.fromkeys(e.pop("candidates", None) or [])
            for line in s.pop("candidates", None) or []:
                head, _, label = line.partition(" ")
                if label == "(player)" or head in self.shown:
                    found[head] = None
                else:
                    found.pop(head, None)
                    found[line] = None
            found |= dict.fromkeys(e.pop("player_candidates", None) or [])
            count = s.pop("count", None)
            s.pop("slot", None)
            span = f" {low}..{high}" if low is not None else ""
            of = f" (of {count})" if count and count > len(found) else ""
            body = ", ".join(found)
            parts.append(f"[{phrase or f'slot {i}'}{span}: {body}{of}{' '.join(_rest(e | s))}]")
        if understood is False:
            parts.append(f"targets not understood: {note}")
        if more:
            parts.append(f"more: {more}")
        return parts + _rest(a)

    def action(self, row: dict[str, Any]) -> None:
        r = dict(row)
        kind, cid, face, keyword, alternative, cost, mana_cost = _take(
            r, "kind", "card_id", "spell_face", "keyword", "alternative_cost", "cost", "mana_cost"
        )
        zone, index, produces, affordable, reason = _take(
            r, "from_zone", "ability_index", "produces", "affordable", "unaffordable_reason"
        )
        pays, engine, api = _take(r, "pays_with", "target_slots", "targets")
        if r.get("player") == self.me:
            del r["player"]
        if r.get("color_choice_count") == 0:
            del r["color_choice_count"]
        unnamed = kind == "activate_mana" and cid in self.shown  # its board line names it
        parts = [kind, cid, "" if unnamed else self.names.get(cid, "")]
        parts += [face and f"face {face}", keyword, alternative if alternative != keyword else ""]
        parts += [zone and zone not in ("hand", "battlefield") and f"from {zone}" or ""]
        parts += [f"ab{index}" if index is not None else "", cost]
        parts += [f"mana cost {mana_cost}" if mana_cost not in (None, cost) else ""]
        parts += [f"-> {produces}" if produces else ""]
        parts += [f"affordable={affordable}" if affordable not in (None, "yes") else "", reason]
        if pays:
            sources = []
            for source in pays:
                p = dict(source)
                pid, _, ability, adds = _take(p, "card_id", "name", "ability_index", "adds")
                which = f".ab{ability}" if ability else ""
                sources.append(" ".join([f"{pid}{which}={adds}", *_rest(p)]))
            parts.append("pays " + ", ".join(sources))
        parts += self.target_slots(engine or [], api or {})
        self.add(*parts, *_rest(r))

    def actions(self, available: dict[str, Any]) -> None:
        a = dict(available)
        rows, not_now, _ = _take(a, "actions", "not_now", "targets_note")
        unpaid: dict[str, None] = {}
        if rows:
            self.add("available_actions:")
        for row in rows or []:
            if row.get("kind") == "cast" and row.get("affordable") == "no":
                cid = row.get("card_id")
                how = row.get("spell_face") or row.get("keyword")
                label = self.names.get(cid, cid)
                unpaid[f"{label} ({how})" if how else label] = None
            else:
                self.action(row)
        if unpaid:
            self.add("cannot pay: " + ", ".join(unpaid))
        for row in not_now or []:
            r = dict(row)
            cid, name, why, _ = _take(r, "card_id", "name", "why_not", "castable_now")
            if r.get("zone") == "hand":
                del r["zone"]
            self.add("not_now:", cid, name, *_rest(r), "-", why)
        for part in _rest(a):
            self.add(part)

    # the rest of an answer

    def decision(self, pending: dict[str, Any]) -> None:
        p = dict(pending)
        answer_with, _ = _take(p, "answer_with", "answer_field")
        texts = []  # rules texts are said once, like any other card's
        if details := p.get("card_details"):
            texts = _texts(details)
            p["card_details"] = [
                {k: v for k, v in d.items() if k not in ("oracle_text", "faces")} for d in details
            ]
        self.add("pending_decision:", *_rest(p))
        self.card_texts(texts)
        if answer_with:
            self.add(f"answer_with: {answer_with}")

    def scripts(self, scripts: dict[str, Any]) -> None:
        s = dict(scripts)
        for group in ("applicable", "advice", "armable"):
            for item in s.pop(group, None) or []:
                i = dict(item)
                call = i.pop("call", None)
                self.add(f"scripts.{group}:", *_rest(i))
                if call:
                    self.add(f"call: {call}")
        if arm := s.pop("arm_call", None):
            self.add(f"arm_call: {arm}")
        for part in _rest(s):
            self.add("scripts", part)

    def focus(self, focus: dict[str, Any]) -> None:
        """What `battlefield_state` was asked to narrow to; nothing for the whole board."""
        f = dict(focus)
        sections, omitted, side, _, _ = _take(
            f, "sections", "omitted_sections", "side", "you", "opponents"
        )
        if side not in (None, "both"):
            self.add(f"side: {side}")
        if set(omitted or []) - {"library_contents", "sideboard_contents"}:
            self.add("only:", ", ".join(sections or []))
        for part in _rest(f):
            self.add("focus", part)

    def log(self, log: dict[str, Any]) -> None:
        g = dict(log)
        entries = g.pop("entries", None) or []
        omitted, _ = _take(g, "omitted", "last_seq")
        seen = self.seen
        new = [e for e in entries if e.get("seq", 0) > seen.seq]
        earlier = (omitted or 0) + len(entries) - seen.total - len(new)
        if new or g:
            self.add("recent_log:", *_rest(g))
        if new and earlier > 0:
            # `limit` keeps the newest, so it must reach back over the printed ones too
            self.add(f"{earlier} earlier: game_log since={seen.seq} limit={earlier + len(new)}")
        if entries:
            seen.total = (omitted or 0) + len(entries)
            seen.seq = max(seen.seq, entries[-1].get("seq", 0))
        said = None
        for entry in new:
            e = dict(entry)
            seq, turn, step, action, detail = _take(e, "seq", "turn", "step", "action", "detail")
            if (turn, step) != said:
                said = (turn, step)
                self.add(f"T{turn} {step}:")
            self.add(f"#{seq} {action}", *_rest(detail or {}), *_rest(e))

    def kept(self, verbatim: dict[str, Any]) -> None:
        for key, value in verbatim.items():
            self.add(f"{key}: {_json(value)}")

    def render(self, answer: dict[str, Any]) -> None:
        top = dict(answer)
        verbatim = {key: top.pop(key) for key in _VERBATIM if top.get(key)}
        if not any(key in top for key in _BOARD):
            self.out += _rest(top)
            self.kept(verbatim)
            return
        board = top.pop("board", None)
        if isinstance(board, dict):
            board = dict(board)
            for key in ("game_id", "omitted_sections", "read_the_board_with"):
                board.pop(key, None)
        else:
            board = top
            board.pop("game_id", None)
        outcome = top.pop("outcome", None)
        pending = top.pop("pending_decision", None) or board.pop("pending_decision", None)
        for holder in (outcome, top.get("available_actions")):  # the same question again
            if pending and isinstance(holder, dict):
                again = holder.get("pending_decision") or {}
                if again.get("generation") == pending.get("generation"):
                    holder.pop("pending_decision", None)
        if isinstance(outcome, dict):
            o = dict(outcome)
            allowed = o.pop("allowed", None)
            verdict = {True: "allowed", False: "REFUSED", None: ""}[allowed]
            self.add("outcome:", verdict, *_rest(o))
        for key in ("wake_reason", "stopped_because"):
            if reason := top.pop(key, None) or board.pop(key, None):
                self.add(f"{key}: {reason}")
        if pending:
            self.decision(pending)
        scripts, available, log = (
            top.pop(key, None) or board.pop(key, None)
            for key in ("scripts", "available_actions", "recent_log")
        )
        self.focus(board.pop("focus", None) or {})
        self.state(board)
        if isinstance(available, dict):
            self.actions(available)
        if scripts:
            self.scripts(scripts)
        self.kept(verbatim)
        if log:
            self.log(log)
        for leftover in (top,) if board is top else (board, top):
            for part in _rest(leftover):
                self.add(part)


def _json_of(answer: str) -> dict[str, Any] | None:
    """The JSON object a tool answer carries - a bare JSON answer, or an
    `HTTP <status>` line followed by one - or `None`."""
    text = answer
    if text.startswith("HTTP ") and "\n" in text:
        text = text.split("\n", 1)[1]
    if not text.startswith("{"):
        return None
    try:
        parsed = json.loads(text)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def render(name: str, uid: str, text: str) -> str:
    """The answer of tool `name` for the seat `uid` as short text; `text` that is not a JSON
    object (with or without an `HTTP <status>` first line) comes back as it is."""
    parsed = _json_of(text)
    if parsed is None:
        return text
    # A copy, kept only once the answer is built: what a failed render marked was never sent.
    old = _SEEN.get(uid) or _Seen()
    seen = replace(old, texts=set(old.texts))
    if name == "battlefield_state":  # everything again
        seen.texts.clear()
        if parsed.get("recent_log"):
            seen.seq = seen.total = 0
    answer = _Answer(*_visible_names(uid), seen)
    if text.startswith("HTTP "):
        answer.add(text.split("\n", 1)[0])
    answer.render(parsed)
    offered, seen.offered = seen.offered, []
    answer.card_texts(offered)
    short = "\n".join(line for line in answer.out if line)
    _SEEN[uid] = seen
    return short
