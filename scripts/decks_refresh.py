#!/usr/bin/env python
"""Compare the bundled decks with the current Modern field and write a dated report.

    uv run python scripts/decks_refresh.py [--out decks-refresh] [--playable-only]

Lists come from spellslinger statistics over its public MCP (no login),
legality from Scryfall, support from the engine. `<out>/lists/` is ready to be
used as `DECKS_DIR` entries. `--playable-only` writes only the lists whose
every card is Modern legal and handled by the engine, and reports the rest.
The spellslinger address is `SPELLSLINGER_MCP_URL`, if set.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import time
import urllib.request
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import magic_cards_model
from magic_cards_model.models import Card
from magic_cards_model.support import card_support

from magic_cards_model_api import scryfall
from magic_cards_model_api.api_decks import DECKS_DIR
from magic_cards_model_api.decks import parse_decklist

DAYS = 14
TOP = 24
OWNER = {"prison_tron", "orzhov_martyr", "devoted_combo", "boros_energy"}


def spellslinger() -> Any:
    path = Path(magic_cards_model.__file__).parents[2] / "scripts" / "spellslinger_client.py"
    spec = importlib.util.spec_from_file_location("spellslinger_client", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    url = os.environ.get("SPELLSLINGER_MCP_URL", module.DEFAULT_URL)
    return module.SpellslingerClient(module.MCPTransport(url))


def fetch_field(today: date) -> list[dict[str, Any]]:
    """One call per day: the tool truncates a longer window to about 20 decks."""
    client = spellslinger()
    decks: dict[str, dict[str, Any]] = {}
    for back in range(DAYS):
        day = (today - timedelta(back)).isoformat()
        result = client.statistics_decks(
            format="modern", date_from=day, date_to=day, limit=200, include_cards="full"
        )
        for deck in result["items"] if isinstance(result, dict) else result:
            decks[deck["id"]] = deck
    return list(decks.values())


def card_name(name: str) -> str:
    return re.sub(r"\s*/+\s*", " // ", name.strip())


def counts(cards: list[dict[str, Any]]) -> Counter[str]:
    total: Counter[str] = Counter()
    for card in cards:
        total[card_name(card["name"])] += card["count"]
    return total


# The statistics service omits a field it has no value for (`pilot`, `source_url`,
# `archetype_name`, `side_json`, `finish`); Videre decks never have a `source_url`.
def best_lists(field: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """slug -> the best finishing, then newest, 60+15 list of the TOP archetypes."""
    groups: defaultdict[str, list[dict[str, Any]]] = defaultdict(list)
    for deck in field:
        name = (deck.get("archetype_name") or "unknown").lower()
        slug = re.sub(r"[^a-z0-9]+", "_", name.replace("/", ""))
        groups[slug.strip("_")].append(deck)
    best: dict[str, dict[str, Any]] = {}
    for slug, decks in sorted(groups.items(), key=lambda item: (-len(item[1]), item[0])):
        full = [
            d
            for d in decks
            if sum(counts(d["main_json"]).values()) == 60
            and sum(counts(d.get("side_json") or []).values()) == 15
        ]
        if len(best) < TOP and full and slug not in OWNER | {"other", "unknown"}:
            full.sort(key=lambda d: d["tournament_date"], reverse=True)
            best[slug] = min(full, key=lambda d: d.get("finish") or 999)
    return best


def render(slug: str, deck: dict[str, Any]) -> str:
    deck_id = deck["source_deck_id"]
    if deck_id.isdigit():  # only mtgtop8 ids are bare numbers
        deck_id = f"mtgtop8-{deck_id}"
    head = (
        f"# {slug.replace('_', ' ').capitalize()} - pilot {deck.get('pilot') or 'unknown'}, "
        f"{deck['tournament_date'][:10]}, source {deck_id}\n"
        "# mainboard 60, sideboard 15\n"
    )
    boards = [
        "".join(f"{n} {name}\n" for name, n in counts(deck[key]).items())
        for key in ("main_json", "side_json")
    ]
    return head + "\n".join(boards)


def cards_of(text: str) -> tuple[Counter[str], Counter[str]]:
    boards = []
    for board in parse_decklist(text):
        total: Counter[str] = Counter()
        for n, name in board:
            total[card_name(name)] += n
        boards.append(total)
    return boards[0], boards[1]


def scryfall_cards(names: list[str]) -> dict[str, dict[str, Any]]:
    """Fresh printings, because pooled and cached ones keep old legalities."""
    found: dict[str, dict[str, Any]] = {}
    for start in range(0, len(names), 75):
        chunk = names[start : start + 75]
        body = {"identifiers": [{"name": n.split(" // ")[0]} for n in chunk]}
        request = urllib.request.Request(
            "https://api.scryfall.com/cards/collection",
            data=json.dumps(body).encode(),
            headers={
                "User-Agent": "magic-cards-model-api/0.1",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(request, timeout=60) as response:
            data = json.load(response)["data"]
        by_name = {c["name"].lower(): c for c in data}
        by_name |= {c["name"].split(" // ")[0].lower(): c for c in data}
        for name in chunk:
            card = by_name.get(name.lower()) or by_name.get(name.split(" // ")[0].lower())
            if card:
                found[name] = card
        time.sleep(0.1)
    return found


def build_report(
    today: date,
    bundled: dict[str, str],
    best: dict[str, dict[str, Any]],
    cards: dict[str, dict[str, Any]],
    names: dict[str, set[str]],
) -> tuple[str, dict[str, str | None]]:
    """The report, and the cards that keep a list from being played.

    Each comes with why the engine does not handle it, None if it is only illegal.
    """
    changed = []
    for slug, deck in best.items():
        new = (counts(deck["main_json"]), counts(deck["side_json"]))
        source = (
            f"{deck.get('pilot') or 'unknown'}, {deck['tournament_date'][:10]}, "
            f"{deck.get('source_url') or deck['source_deck_id']}"
        )
        if slug not in bundled:
            changed.append(f"- {slug}: new archetype - {source}")
            continue
        old = cards_of(bundled[slug])
        moved = sum((new[i] - old[i]).total() for i in (0, 1))
        if moved:
            changed.append(f"- {slug}: {moved} cards differ - {source}")
    gone = sorted(set(bundled) - set(best) - OWNER)

    def where(name: str) -> str:
        return ", ".join(sorted(names[name]))

    illegal, unhandled, unpooled = [], [], []
    blocked: dict[str, str | None] = {}
    for name in sorted(names):
        raw = cards.get(name)
        if raw is None:
            unhandled.append(f"- {name}: not found on Scryfall ({where(name)})")
            blocked[name] = "not found on Scryfall"
            continue
        if (status := scryfall.modern_status(raw)) != "legal":
            illegal.append(f"- {name}: {status} ({where(name)})")
            blocked[name] = None
        try:
            support = card_support(Card.model_validate(raw)).status
        except Exception:  # noqa: BLE001 - an unloadable card is a finding
            support = "does not load"
        if support != "handled":
            unhandled.append(f"- {name}: {support} ({where(name)})")
            blocked[name] = support
        if scryfall.load_pooled(name) is None:
            unpooled.append(name)

    sections = {
        "Changed lists": changed,
        f"Bundled but outside the top {TOP}": [", ".join(gone)] if gone else [],
        "Not legal in Modern": illegal,
        "Cards the engine does not handle": unhandled,
        "No printing in the engine pool": [", ".join(unpooled)] if unpooled else [],
    }
    report = f"# Modern decks refresh {today.isoformat()}\n" + "".join(
        f"\n## {title}\n" + "".join(f"{line}\n" for line in lines or ["none"])
        for title, lines in sections.items()
    )
    return report, blocked


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=Path("decks-refresh"))
    parser.add_argument("--playable-only", action="store_true")
    args = parser.parse_args()
    out = args.out
    today = date.today()

    field = fetch_field(today)
    if not field:
        print("no decks from spellslinger statistics in the window")
        return 1
    best = best_lists(field)
    bundled = {p.stem: p.read_text() for p in sorted(DECKS_DIR.glob("*.txt"))}
    names: defaultdict[str, set[str]] = defaultdict(set)
    texts = list(bundled.items()) + [(slug, render(slug, deck)) for slug, deck in best.items()]
    for slug, text in texts:
        for board in cards_of(text):
            for name in board:
                names[name].add(slug)
    report, blocked = build_report(today, bundled, best, scryfall_cards(sorted(names)), names)

    (out / "lists").mkdir(parents=True, exist_ok=True)
    skipped = []
    for slug, deck in best.items():
        path = out / "lists" / f"{slug}.txt"
        text = render(slug, deck)
        missing = sorted(blocked.keys() & set().union(*cards_of(text)))
        if args.playable_only and missing:
            path.unlink(missing_ok=True)
            skipped.append(f"- {slug}: {', '.join(missing)}\n")
        else:
            path.write_text(text)
    if args.playable_only:
        report += "\n## Lists not written\n" + "".join(skipped or ["none\n"])
    (out / f"{today.isoformat()}.md").write_text(report)
    engine_work = {
        name: {"status": status, "decks": sorted(names[name])}
        for name, status in blocked.items()
        if status
    }
    (out / "blocked_cards.json").write_text(json.dumps(engine_work))
    print(report, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
