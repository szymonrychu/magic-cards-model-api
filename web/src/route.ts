/** `/<game id>/replay`, the finished game stepped through. */
export function isReplayPath(path: string): boolean {
  return /^\/[0-9a-f]{32}\/replay\/?$/.test(path);
}

/** The game id of a page at `/<32 hex>/`, or null for any other page. */
export function gameIdFromPath(path: string): string | null {
  return /^\/([0-9a-f]{32})(?:\/|$)/.exec(path)?.[1] ?? null;
}
