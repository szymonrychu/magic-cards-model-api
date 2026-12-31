#!/usr/bin/env python
"""Run `decks_refresh.py` and publish its lists to the live decks ConfigMap.

    python scripts/decks_publish.py [--seed]

The refresh writes only lists that are legal and playable. Every published list
is checked for legality again, so a banned one is marked until a refresh replaces
it. Keys are only added or overwritten, never removed. `--seed` publishes the
image's own lists without fetching anything, and never fails.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

from kubernetes import client, config

from magic_cards_model_api import scryfall
from magic_cards_model_api.decks import card_name, parse_decklist

BUNDLED = Path(__file__).resolve().parents[1] / "decks"
REPORT = "report.json"
MARK = "# NOT LEGAL in Modern: "


def card_names(text: str) -> set[str]:
    return {name for board in parse_decklist(text) for _, name in board}


def illegal_cards(names: set[str]) -> set[str]:
    """Asked fresh: pooled and cached printings keep old legalities."""
    import decks_refresh

    cards = decks_refresh.scryfall_cards(sorted(names))
    return {name for name, raw in cards.items() if scryfall.modern_status(raw) != "legal"}


def marked(lists_: dict[str, str]) -> tuple[dict[str, str], dict[str, list[str]]]:
    """The lists with a first line naming their illegal cards, and those cards per list."""
    plain = {
        name: "".join(x for x in text.splitlines(keepends=True) if not x.startswith(MARK))
        for name, text in lists_.items()
    }
    names = {name: card_names(text) for name, text in plain.items()}
    banned = illegal_cards(set().union(*names.values()))
    illegal = {name: sorted(cards & banned) for name, cards in names.items() if cards & banned}
    for name, cards in illegal.items():
        plain[name] = f"{MARK}{', '.join(cards)}\n{plain[name]}"
    return plain, illegal


def merge(old: dict[str, str], bundled: dict[str, str], fetched: dict[str, str]) -> dict[str, str]:
    """The image's lists, under every earlier refresh, under this one."""
    refreshed = set(json.loads(old.get(REPORT, "{}")).get("refreshed", []))
    kept = {name: old[name] for name in refreshed if name in old}
    data = old | bundled | kept | fetched
    data.pop(REPORT, None)
    return data


def publish(
    old: dict[str, str],
    bundled: dict[str, str],
    fetched: dict[str, str],
    markdown: str | None,
    blocked: dict[str, dict] | None = None,
) -> dict[str, str]:
    """The new ConfigMap data. `markdown` and `blocked` come from the refresh, None when seeding."""
    report = json.loads(old.get(REPORT, "{}"))
    data = merge(old, bundled, fetched)
    if markdown is not None:
        data, report["illegal"] = marked(data)
        report |= {"date": date.today().isoformat(), "report": markdown}
        had = set().union(*(card_names(text) for name, text in old.items() if name != REPORT))
        brought = set().union(*map(card_names, fetched.values()))
        new = set(map(card_name, brought)) - set(map(card_name, had))
        report |= {"new_cards": sorted(new), "blocked_cards": blocked or {}}
    report["refreshed"] = sorted(set(report.get("refreshed", [])) | set(fetched))
    return data | {REPORT: json.dumps(report, indent=1)}


def lists(directory: Path) -> dict[str, str]:
    return {p.name: p.read_text() for p in sorted(directory.glob("*.txt"))}


def refresh() -> tuple[dict[str, str], str, dict[str, dict]]:
    with tempfile.TemporaryDirectory() as out:
        script = Path(__file__).with_name("decks_refresh.py")
        subprocess.run([sys.executable, str(script), "--playable-only", "--out", out], check=True)
        markdown = "".join(p.read_text() for p in Path(out).glob("*.md"))
        blocked = json.loads((Path(out) / "blocked_cards.json").read_text())
        return lists(Path(out) / "lists"), markdown, blocked


def run(seed: bool) -> None:
    name, namespace = os.environ["DECKS_CONFIGMAP"], os.environ["DECKS_NAMESPACE"]
    fetched, markdown, blocked = ({}, None, None) if seed else refresh()
    config.load_incluster_config()
    api = client.CoreV1Api()
    old = api.read_namespaced_config_map(name, namespace).data or {}
    data = publish(old, lists(BUNDLED), fetched, markdown, blocked)
    api.patch_namespaced_config_map(name, namespace, {"data": data})
    print(data[REPORT])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", action="store_true")
    seed = parser.parse_args().seed
    try:
        run(seed)
    except Exception as exc:  # noqa: BLE001 - a failed seed hook would roll the release back
        if not seed:
            raise
        print(f"seed failed, the next refresh fills the ConfigMap: {exc!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
