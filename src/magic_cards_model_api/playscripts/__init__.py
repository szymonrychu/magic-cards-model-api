"""Play scripts: declarative chains a seat runs, checked before they ever run.

- `schema` - the closed, bounded pydantic model (design D2) and its coded errors.
- `selectors` - a pure match of characteristics against one CardView.
- `conditions` - a pure evaluation of a script's `true`/`false` over the
  redacted state view only.
- `inputs` - `decks/<slug>/plays/inputs.json` and the built-in
  `opposing_archetype`.
- `lint` - the corpus gate on a play script, sharing its codes, input
  vocabulary and conflict warnings verbatim with mtg-decks'
  `scripts/check_plays.py`. A machine-read string equal to a card name is
  refused as `card-name-in-field` in a phrase too, basic land names included
  (`oracle_has: "Island"`); a subtype selector (`subtypes_any: ["Island"]`)
  is the intended form.
- `report` - what a seat's ledger says about its plays: offers and their
  outcomes, hand-played lines, decisions no play covers.
"""
