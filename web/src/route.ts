/** `/<game id>/replay`, the finished game stepped through. */
export function isReplayPath(path: string): boolean {
  return /^\/[0-9a-f]{32}\/replay\/?$/.test(path);
}

/** The game id of a page at `/<32 hex>/`, or null for any other page. */
export function gameIdFromPath(path: string): string | null {
  return /^\/([0-9a-f]{32})(?:\/|$)/.exec(path)?.[1] ?? null;
}

/** The past-match page at `/history` or `/history/statistics`. */
export function pastPageFromPath(path: string): "history" | "past" | null {
  const found = /^\/history(\/statistics)?\/?$/.exec(path);
  return found ? (found[1] ? "past" : "history") : null;
}
