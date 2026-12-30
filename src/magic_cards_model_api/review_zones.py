"""Which cards each player could see, woven into the finished game's log."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from typing import Any

from . import visibility
from .sim import gamelog

Zones = dict[str, str]
_NONE = "none"


def _grouped(names: Iterable[str]) -> str:
    return ", ".join(
        f"{name} x{count}" if count > 1 else name for name, count in Counter(names).items()
    )


def _name(card: Mapping[str, Any]) -> str:
    """What the object is now; `card_name`, the printed card, only when it has no name of its
    own, which is a face-down card this viewer may look at."""
    return card.get("name") or card.get("card_name") or "unknown card"


def _on_battlefield(card: Mapping[str, Any], phased: bool = False) -> str:
    text = _name(card) if card.get("face_up", True) else "face-down card"
    status = card.get("status") or {}
    printed = card.get("card_name")
    if status.get("is_copy") and not status.get("token") and printed not in (None, text):
        text += f" (printed {printed})"
    if card.get("power") is not None:
        text += f" {card['power']}/{card.get('toughness')}"
    if card.get("tapped"):
        text += " (tapped)"
    if counters := {kind: n for kind, n in (card.get("counters") or {}).items() if n}:
        text += " [" + ",".join(f"{kind}={n}" for kind, n in sorted(counters.items())) + "]"
    return text + (" (phased out)" if phased else "")


def _public(view: Mapping[str, Any]) -> Zones:
    zones: Zones = {}
    players = [player["username"] for player in view["players"]]
    permanents = [(card, False) for card in view["battlefield"]]
    permanents += [(card, True) for card in view.get("phased_out", ())]
    for player in players:
        mine = [_on_battlefield(c, gone) for c, gone in permanents if c.get("controller") == player]
        if mine:
            zones[f"battlefield {player}"] = _grouped(sorted(mine))
    for player in players:
        if cards := view["graveyards"].get(player):
            zones[f"graveyard {player}"] = _grouped(map(_name, cards))
    linked = {card["id"]: _name(card) for card, _ in permanents if card.get("face_up", True)}
    for player in players:
        exiled = []
        for card in view["exile"]:
            if card.get("owner") != player or not card.get("face_up", True):
                continue
            host = linked.get((card.get("exile_pile") or {}).get("linked_permanent_id"))
            exiled.append(f"{_name(card)} (with {host})" if host else _name(card))
        if exiled:
            zones[f"exile {player}"] = _grouped(sorted(exiled))
    stack = []
    for entry in view["stack"]:
        face_up = entry.get("face_up", True)
        text = f"{_name(entry) if face_up else 'face-down spell'} ({entry.get('controller')})"
        if targets := entry.get("targets"):
            text += " -> " + ", ".join(targets)
        stack.append(text)
    if stack:
        zones["stack, top first"] = "; ".join(stack)
    return zones


def _seen_by(view: Mapping[str, Any], player: str) -> Zones:
    mine = visibility.redact_view(dict(view), player)
    hands = mine["hands"]
    zones: Zones = {"own hand": _grouped(sorted(map(_name, hands.get(player, ())))) or _NONE}
    for other, cards in hands.items():
        if other != player and cards:
            zones[f"{other}'s hand (under your control)"] = _grouped(sorted(map(_name, cards)))

    known_hands: dict[str, dict[str, str]] = {}
    libraries: dict[str, dict[int, str]] = {}
    sideboards: dict[str, dict[str, str]] = {}
    for block in mine.get("known_cards", {}).values():
        for found, cards in ((known_hands, block["hand"]), (sideboards, block["sideboard"])):
            for card in cards:
                found.setdefault(card["owner"], {})[card["id"]] = _name(card)
        for record in block["library"]:
            top = libraries.setdefault(record["card"]["owner"], {})
            top[record["index_from_top"] + 1] = _name(record["card"])
    for owner, cards in known_hands.items():
        if owner not in hands or not hands[owner]:
            zones[f"known in {owner}'s hand"] = _grouped(sorted(cards.values()))
    for owner, places in libraries.items():
        whose = "own" if owner == player else f"{owner}'s"
        zones[f"known in {whose} library, place from top"] = ", ".join(
            f"#{place} {name}" for place, name in sorted(places.items())
        )
    for owner, cards in sideboards.items():
        zones[f"known in {owner}'s sideboard"] = _grouped(sorted(cards.values()))

    hidden = []
    for place, cards in (
        ("exile", mine["exile"]),
        ("battlefield", mine["battlefield"] + mine.get("phased_out", [])),
        ("stack", mine["stack"]),
    ):
        for card in cards:
            if card.get("face_up", True):
                continue
            whose = card.get("owner" if place == "exile" else "controller")
            hidden.append(f"{card.get('card_name') or 'unknown card'} ({place}, {whose}'s)")
    if hidden:
        zones["face-down"] = _grouped(sorted(hidden))
    return zones


def zones(view: Mapping[str, Any]) -> Zones:
    """The listed zones of one recorded `serialize.frame_view`, as `{label: cards}`."""
    public = _public(visibility.redact_view(dict(view), None))
    out = {f"public: {key}": value for key, value in public.items()}
    for player in (p["username"] for p in view["players"]):
        out.update(
            {f"{player} sees: {key}": value for key, value in _seen_by(view, player).items()}
        )
    return out


def weave(lines: list[gamelog.LogLine], states: Mapping[int, Zones]) -> list[str]:
    """The log's text lines, with every zone at the first row and each turn header, and between
    them the zones that changed under the row that changed them."""
    out: list[str] = []
    shown: Zones = {}
    full = True
    for line in lines:
        out.append(line.text)
        if line.header:
            full = True
            continue
        now = states.get(line.seq)
        if now is None:
            continue
        if full:
            changed = now
        else:
            changed = {key: value for key, value in now.items() if shown.get(key) != value}
            changed.update({key: _NONE for key in shown if key not in now})
        out.extend(gamelog.ascii_text(f"   {key}: {value}") for key, value in changed.items())
        shown, full = now, False
    return out
