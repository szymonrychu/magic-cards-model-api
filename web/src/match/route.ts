/** The match page of the match `gameId` belongs to. The game-over screen opens it
 * with `location.assign(matchPath(gameId))`. */
export const matchPath = (gameId: string) => `/${encodeURIComponent(gameId)}/match`;

/** The replay page of one game, built elsewhere (web/src/replay). */
export const replayPath = (gameId: string) => `/${encodeURIComponent(gameId)}/replay`;

export const matchGameFromPath = (path: string): string | null => /^\/([0-9a-f]{32})\/match\/?$/.exec(path)?.[1] ?? null;
