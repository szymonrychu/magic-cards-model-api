# play-magic

Install in namespace `mtg-engine` only: names are fixed (`mtg-stack`, `mtg-api`, `mtg-agent`)
because the app's env refers to them. The first install over the hand-applied objects needs
`helm --take-ownership` (helmfile: `takeOwnership: true`).

The chart creates no storage and no Secrets. Needed beforehand:

- CNPG cluster `mtg-database` (gives Secret `mtg-database-app`), used by the pre-upgrade migration Job
- PVCs `mtg-scryfall-cache` and `mtg-agent-memory`
- Secrets `regcred`, `mtg-agent`, `mtg-decks-git`; optional `mtg-ops`, `mtg-sim`

`env` is a list, so an override replaces all of it.
