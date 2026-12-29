// The requests of a best of three, and which game on the list belongs to one.
import type { MatchesResponse, MatchSummary, MatchView } from "../api/schema.gen";
import { config, http } from "../logic/api";
import type { ApiError } from "./api";

export const MATCHES_KEY = "mcm.matches.v1";

export type LiveMatch = {
  id: string;
  /** Of the game on the row. */
  number: number;
  running: boolean;
};

const at = (id: string, path: string, uid?: string | null) =>
  `${config.apiBase()}/matches/${encodeURIComponent(id)}${path}${uid ? `?uid=${encodeURIComponent(uid)}` : ""}`;

export const readMatch = (id: string, uid: string) => http.api<MatchView>("GET", at(id, "", uid));
export const leaveMatch = (id: string, uid?: string | null) => http.api<MatchView>("POST", at(id, "/leave", uid));
export const rematch = (id: string) => http.api<MatchView>("POST", at(id, "/rematch"));

function savedMatches(storage: Storage | null): Record<string, string> {
  try {
    return JSON.parse(storage?.getItem(MATCHES_KEY) || "{}") ?? {};
  } catch {
    return {};
  }
}

export function rememberMatch(storage: Storage | null, gameId: string, matchId: string): void {
  try {
    storage?.setItem(MATCHES_KEY, JSON.stringify({ ...savedMatches(storage), [gameId]: matchId }));
  } catch {
    // no storage: a signed-in player's matches are still found on the server
  }
}

export function matchByGame(matches: Pick<MatchSummary, "match_id" | "status" | "games">[]): Record<string, LiveMatch> {
  return Object.fromEntries(
    matches.flatMap((match) =>
      match.games.map((game) => [
        game.game_id,
        { id: match.match_id, number: game.game_number, running: match.status === "playing" || match.status === "between" },
      ]),
    ),
  );
}

/** The matches of these games: the login's, else those this browser started. */
export async function matchesOf(storage: Storage | null, rows: { gameId: string; myUid: string | null }[]) {
  try {
    return matchByGame((await http.api<MatchesResponse>("GET", `${config.apiBase()}/me/matches`)).matches);
  } catch (e) {
    if ((e as ApiError).status !== 404) return {};
  }
  const saved = savedMatches(storage);
  const found = rows.flatMap((row) => (saved[row.gameId] && row.myUid ? [readMatch(saved[row.gameId], row.myUid)] : []));
  return matchByGame((await Promise.allSettled(found)).flatMap((r) => (r.status === "fulfilled" ? [r.value] : [])));
}
