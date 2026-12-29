import type { PastGamesResponse, StatisticsResponse } from "../api/schema.gen";
import { config, http } from "../logic/api";
import { games } from "../lobby/api";
import type { GameRow } from "../lobby/model";
import { query, type Filters } from "./model";

export const PAGE = 20;

export const pastGames = (filters: Filters, offset: number) =>
  http.api<PastGamesResponse>("GET", `${config.apiBase()}/me/results?${query(filters, { offset, limit: PAGE })}`);

export const statistics = (filters: Filters) =>
  http.api<StatisticsResponse>("GET", `${config.apiBase()}/me/statistics?${query({ ...filters, outcome: "" })}`);

/** The games still on that this browser or login holds a seat of. */
export async function liveGames(storage: Storage | null): Promise<GameRow[]> {
  return (await games(storage)).filter((row) => !row.over && !row.unloadable && row.myUid);
}
