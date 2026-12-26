#!/usr/bin/env python
"""Run `decks_refresh.py` and publish its playable lists to the live decks ConfigMap.

    python scripts/decks_publish.py [--seed]

A list replaces the old one only when the engine handles all its cards; the rest
is named in `report.json`. Keys are only added or overwritten, never removed.
`--seed` publishes the image's own lists without fetching anything.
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

from magic_cards_model_api.api_decks import _resolve_all
from magic_cards_model_api.decks import deck_support_warnings_from_cards, parse_decklist

BUNDLED = Path(__file__).resolve().parents[1] / "decks"
REPORT = "report.json"


def blockers(text: str) -> list[str]:
    """The cards of a list the engine cannot play."""
    names = sorted({name for board in parse_decklist(text) for _, name in board})
    cards, errors = _resolve_all(names)
    warnings = deck_support_warnings_from_cards(cards)
    return sorted([e["card"] for e in errors] + [w["card"] for w in warnings])


def merge(
    old: dict[str, str], bundled: dict[str, str], fetched: dict[str, str]
) -> dict[str, str]:
    """The new ConfigMap data: the image's lists, under every earlier refresh, under this one."""
    report = json.loads(old.get(REPORT, "{}"))
    refreshed = set(report.get("refreshed", []))
    missing = {name: blockers(text) for name, text in fetched.items()}
    good = {name: text for name, text in fetched.items() if not missing[name]}
    if fetched:
        report = {
            "date": date.today().isoformat(),
            "missing": {name: cards for name, cards in missing.items() if cards},
        }
    report["refreshed"] = sorted(refreshed | set(good))
    kept = {name: old[name] for name in refreshed if name in old}
    return old | bundled | kept | good | {REPORT: json.dumps(report, indent=1)}


def lists(directory: Path) -> dict[str, str]:
    return {p.name: p.read_text() for p in sorted(directory.glob("*.txt"))}


def refresh() -> dict[str, str]:
    with tempfile.TemporaryDirectory() as out:
        script = Path(__file__).with_name("decks_refresh.py")
        subprocess.run([sys.executable, str(script), "--out", out], check=True)
        fetched = lists(Path(out) / "lists")
    if not fetched:
        raise SystemExit("the refresh wrote no list")
    return fetched


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", action="store_true")
    seed = parser.parse_args().seed
    name, namespace = os.environ["DECKS_CONFIGMAP"], os.environ["DECKS_NAMESPACE"]

    fetched = {} if seed else refresh()
    config.load_incluster_config()
    api = client.CoreV1Api()
    old = api.read_namespaced_config_map(name, namespace).data or {}
    data = merge(old, lists(BUNDLED), fetched)
    api.patch_namespaced_config_map(name, namespace, {"data": data})
    print(data[REPORT])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
