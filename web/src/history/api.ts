import type { PastGamesResponse, StatisticsResponse } from "../api/schema.gen";
import type { LobbyGame } from "../api/types";
import { config, http } from "../logic/api";
import { lobby, type LobbyRow } from "../logic/lobby";
import { query, type Filters } from "./model";

export const PAGE = 20;

export const pastGames = (filters: Filters, offset: number) =>
  http.api<PastGamesResponse>("GET", `${config.apiBase()}/me/results?${query(filters, { offset, limit: PAGE })}`);

export const statistics = (filters: Filters) =>
  http.api<StatisticsResponse>("GET", `${config.apiBase()}/me/statistics?${query({ ...filters, outcome: "" })}`);

/** The games still on that this browser or login holds a seat of. */
export async function liveGames(storage: Storage | null): Promise<LobbyRow[]> {
  const saved = lobby.loadSavedGames(storage);
  const uids = [...new Set(saved.flatMap((g) => [g.uid, g.aiUid]).filter((uid): uid is string => !!uid))];
  const tail = uids.length ? `?uids=${encodeURIComponent(uids.join(","))}` : "";
  const { games } = await http.api<{ games: LobbyGame[] }>("GET", `${config.lobbyBase()}/games${tail}`);
  const rows = lobby.lobbyViewModel(games, saved) as Array<LobbyRow & { unloadable?: string | null }>;
  return rows.filter((row) => !row.over && !row.archived && !row.unloadable && row.myUid);
}
