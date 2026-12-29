/** The game id of a page at `/<32 hex>/`, or null for any other page. */
export function gameIdFromPath(path: string): string | null {
  return /^\/([0-9a-f]{32})(?:\/|$)/.exec(path)?.[1] ?? null;
}

/** The past-match page named by the address: `/?history` or `/?past`. A query,
 * because the server answers the page only at `/` and at a game's address. */
export function pastPageFromSearch(search: string): "history" | "past" | null {
  const params = new URLSearchParams(search);
  return params.has("past") ? "past" : params.has("history") ? "history" : null;
}
