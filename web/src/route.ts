/** The game id of a page at `/<32 hex>/`, or null for any other page. */
export function gameIdFromPath(path: string): string | null {
  return /^\/([0-9a-f]{32})(?:\/|$)/.exec(path)?.[1] ?? null;
}
