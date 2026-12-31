# play-magic

Install in namespace `mtg-engine` only: names are fixed (`mtg-stack`, `mtg-api`) because the
app's env refers to them. The first install over the hand-applied objects needs
`helm --take-ownership` (helmfile: `takeOwnership: true`).

The chart creates no storage and no Secrets. Needed beforehand:

- CNPG cluster `mtg-database` (gives Secret `mtg-database-app`), used by the pre-upgrade migration Job
- PVC `mtg-scryfall-cache`
- Secret `regcred`; optional `mtg-ops`, `mtg-sim`
- with `sessionSeats.enabled`: the Secrets of `sessionSeats.mcpTokenSecret` and
  `sessionSeats.guides.tokenSecret`
- with `playerDocuments.enabled`: Secret `play-magic-rag-writer`, key `client_secret`

Secret keys: `mtg-ops` `OPS_TOKEN`; `mtg-sim` `MTG_SIM_TOKEN`; the guides token (default
`mtg-decks-git`) `GH_PAT` (fine-grained, the guides repository only). Env from a Secret is
read at Pod start, so restart `mtg-stack` after a change. `SCRIPTS_ENABLED=false` turns
agent-authored scripts and guide changes off.

`env` is a list, so an override replaces all of it.

`sessionSeats.enabled=true` adds the operator URL, the pool list, the `/seat/mcp` bearer and the
guides token on top of whatever `env` holds, and with them simulator matches (their opponent is a
Session of the session operator). The lobby has no AI seats, buddies, play scripts or reviews
unless `sessionSeats.lobby=true`, which sets `AI_SEAT_MODE=session` (every other value, and none,
is off) and the default model and effort of the first seat.

It also renders, into `sessionSeats.poolNamespace` (`ai`), an Agent and SessionPool per entry of
`seats` plus `play-magic-buddy` and `-review` (reviews and play scripts), and the Role that lets `mtg-api` read
their token Secrets. The deploying account needs write access to that namespace. Needed there
beforehand, not part of this chart: the AgentAuth of `agent.authRef`, the Secrets of
`agent.imagePullSecrets` and `mtg-seat`, the AgentMcpServers `mtg-seat` and `mtg-review`, and the network rule that lets `mtg-stack` call the operator API. Idle pools hold
no pods; a started session requests `agent.resources`.

`sessionSeats.documents.enabled=true` lets the AI seats, and no other pool, call `search` and
`get_document` of the AgentMcpServers `play-magic-player-rag-mtg` and
`play-magic-player-rag-lessons`, and adds the paragraph about them to the seat brief. It is the only switch; new sessions follow it.

`decksRefresh.enabled=true` adds a weekly CronJob (`scripts/decks_publish.py`) that writes the
refreshed lists to ConfigMap `mtg-decks-live`, mounted as `DECKS_DIR`. A list is replaced only by a
legal one the engine can play; a list that became illegal gets a `# NOT LEGAL` line and an entry in
`report.json`, which also carries `new_cards` (cards the last refresh brought that the lists did not
have) and `blocked_cards` (cards the engine does not handle, with their status and decks). The
spellslinger NetworkPolicy must admit pods `app.kubernetes.io/name:
mtg-decks-refresh`, which also need the Kubernetes API and api.scryfall.com.
