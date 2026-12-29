/** The match page of the match `gameId` belongs to (webui/f11-match's
 * `matchPath`, which replaces this when that branch is joined). */
export const nextGamePath = (gameId: string) => `/${encodeURIComponent(gameId)}/match`;
