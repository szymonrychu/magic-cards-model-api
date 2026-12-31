"""The play-script schema in pieces, for a session that writes a script (`script_format`): a
short index first, then only the parts the draft needs."""

from __future__ import annotations

import json
import re
from typing import Any

from .schema import json_schema

#: Which part holds which definition of the schema; each has one home.
PARTS = {
    "conditions": (
        "When CountCondition ZoneSizeCondition LifeCondition StackTopCondition LandDropCondition "
        "UntappedManaCondition ManaPoolCondition TurnCondition InputCondition "
        "PendingDecisionCondition CompareCondition AllOfCondition CountOperand ZoneSizeOperand "
        "LifeOperand UntappedManaOperand ManaPoolOperand PowerSumOperand ToughnessSumOperand "
        "NOperand"
    ),
    "selectors": "Selector Comparison CounterComparison Affordable MissingFrom",
    "cast": (
        "CastMove PlayLandMove KeywordActionMove PassMove ZonedCard LandCard CardTarget "
        "PlayerTarget Pick ModeChoice OptionalCost"
    ),
    "activate": "ActivateMove SacrificeChoice DiscardChoice",
    "combat": (
        "DeclareAttackersMove DeclareBlockersMove AttackGroup DefenderPlayer DefenderCard Block "
        "AttackerPick BlockerPick"
    ),
    "answers": "AnswerMove Answer AnswerPick ChoiceFromCard DamagePolicy MulliganMove",
    "repeat": "RepeatMove",
}

EXAMPLE = {
    "schema_version": 1,
    "id": "flash-in-at-end-step",
    "name": "Cast a flash creature at their end step",
    "priority": 10,
    "opposing_archetypes": ["*"],
    "when": {"whose_turn": "theirs", "steps": ["end_step"], "stack": "empty"},
    "true": [
        {
            "kind": "count",
            "zone": "hand",
            "side": "me",
            "op": ">=",
            "n": 1,
            "select": {"keywords_any": ["Flash"], "affordable": {"extra": 0}},
        }
    ],
    "moves": [{"kind": "cast", "card": {"zone": "hand", "select": {"keywords_any": ["Flash"]}}}],
}

_REFERENCE = re.compile(r" \((?:CR|FB2|FD\d|O\d)[^)]*\)")


def _lean(node: Any) -> Any:
    """`node` without what tells a writer nothing: titles, discriminators (each kind is a
    `const` already), null defaults and rule numbers."""
    if isinstance(node, list):
        return [_lean(item) for item in node]
    if not isinstance(node, dict):
        return node
    out = {}
    for key, value in node.items():
        if key == "discriminator" or (key == "title" and isinstance(value, str)):
            continue
        if key == "default" and value is None:
            continue
        if key == "description" and isinstance(value, str):
            value = _REFERENCE.sub("", " ".join(value.split()))
        out[key] = _lean(value)
    return out


def _dump(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"))


def _index() -> str:
    schema = json_schema()
    fields = _lean(schema["properties"])
    fields["true"]["items"] = fields["false"]["items"] = "see conditions part"
    fields["moves"]["items"] = "see the move kind's part"
    fields["when"] = "see conditions part"
    return "\n".join(
        [
            "A script is one JSON object; no other keys.",
            f"required: {', '.join(schema['required'])}",
            f"fields: {_dump(fields)}",
            "`when` and every `true` must hold, no `false` may; priority 0 disables.",
            f"example: {_dump(EXAMPLE)}",
            "Parts, script_format(ticket, part), load only what the draft uses:",
            "conditions: when, true, false. selectors: any `select` or `prefer`.",
            "cast: cast, play_land, keyword_action, pass, targets, costs. activate: abilities.",
            "combat: attacks, blocks. answers: decisions, mulligan. repeat: loops.",
        ]
    )


def script_format(part: str = "") -> str:
    """The index without a `part`, else that part's definitions of the schema."""
    if not part:
        return _index()
    if part not in PARTS:
        return f"refused: part is one of: {', '.join(PARTS)}"
    defs = json_schema()["$defs"]
    piece = {name: _lean(defs[name]) for name in PARTS[part].split()}
    used = set(re.findall(r"#/\$defs/(\w+)", _dump(piece))) - set(piece)
    also = [other for other, names in PARTS.items() if used & set(names.split())]
    head = f"also used here, in parts: {', '.join(also)}\n" if also else ""
    return head + _dump(piece)
