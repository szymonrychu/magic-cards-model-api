# play-magic

Install in namespace `mtg-engine` only: names are fixed (`mtg-stack`, `mtg-api`, `mtg-agent`)
because the app's env refers to them. The first install over the hand-applied objects needs
`helm --take-ownership` (helmfile: `takeOwnership: true`).

The chart creates no storage and no Secrets. Needed beforehand:

- CNPG cluster `mtg-database` (gives Secret `mtg-database-app`), used by the pre-upgrade migration Job
- PVCs `mtg-scryfall-cache` and `mtg-agent-memory`
- Secrets `regcred`, `mtg-agent`, `mtg-decks-git`; optional `mtg-ops`, `mtg-sim`

Secret keys: `mtg-agent` one of `CLAUDE_CODE_OAUTH_TOKEN` (a `claude setup-token`) or
`ANTHROPIC_API_KEY`; `mtg-decks-git` `GH_PAT` (fine-grained, `mtg-decks` only, Contents
read and write); `mtg-ops` `OPS_TOKEN`; `mtg-sim` `MTG_SIM_TOKEN`. Env from a Secret is
read at Pod start, so restart `mtg-stack` after a change. `SCRIPTS_ENABLED=false` turns
agent-authored scripts and guide changes off.

`env` is a list, so an override replaces all of it.

`decksRefresh.enabled=true` adds a weekly CronJob (`scripts/decks_publish.py`) that writes the
refreshed lists to ConfigMap `mtg-decks-live`, mounted as `DECKS_DIR`. A list is replaced only when
the engine handles all its cards; `report.json` in the ConfigMap names the missing ones. The
spellslinger NetworkPolicy must admit pods `app.kubernetes.io/name: mtg-decks-refresh`.
