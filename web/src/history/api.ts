import type { PastGameSetup, PastGamesResponse, StatisticsResponse } from "../api/schema.gen";
import { config, http } from "../logic/api";
import { games } from "../lobby/api";
import { resolveSeat } from "../game/seats";
import { review as reviews } from "../logic/replay";
import { readReview } from "../match/api";
import type { GameRow } from "../lobby/model";
import { query, type Filters, type PastGame } from "./model";

export const PAGE = 20;

export const pastGames = (filters: Filters, offset: number) =>
  http.api<PastGamesResponse>("GET", `${config.apiBase()}/me/results?${query(filters, { offset, limit: PAGE })}`);

export const pastGameSetup = (gameId: string) =>
  http.api<PastGameSetup>("GET", `${config.apiBase()}/me/results/${encodeURIComponent(gameId)}`);

export const statistics = (filters: Filters) =>
  http.api<StatisticsResponse>("GET", `${config.apiBase()}/me/statistics?${query({ ...filters, outcome: "" })}`);

/** The AI's review of the player's play: the text, or why there is none. */
export async function reviewOf(game: PastGame): Promise<{ text: string | null; failed: boolean }> {
  const { uid } = await resolveSeat(localStorage, game.game_id);
  // a running match closes the game's record, not this route
  if (game.match_id && game.game_number) return readReview({ id: game.match_id, uid }, game.game_number);
  const path = `${config.apiBase()}/games/${encodeURIComponent(game.game_id)}/review?boards=false`;
  const record = await http.api<{ ai_review_failures?: { player?: string | null }[] }>(
    "GET",
    uid ? http.withUid(path, uid) : path,
  );
  const own = reviews.aiReviewsOf(record as unknown as Record<string, unknown>).find((r) => r.player === game.player);
  return {
    text: (own?.text as string | undefined) ?? null,
    failed: !!record.ai_review_failures?.some((f) => f.player === game.player),
  };
}

/** The games still on that this browser or login holds a seat of. */
export async function liveGames(storage: Storage | null): Promise<GameRow[]> {
  return (await games(storage)).filter((row) => !row.over && !row.unloadable && row.myUid);
}
