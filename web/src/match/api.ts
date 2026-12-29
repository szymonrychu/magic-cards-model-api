// The requests of the match page, and the way into a game of a match.
import type { LobbyGamesResponse, MatchReview, MatchView } from "../api/schema.gen";
import { gameAddress, rememberSeat, resolveSeat, savedSeat } from "../game/seats";
import { config, http } from "../logic/api";
import { lobby } from "../logic/lobby";
import { matchesOf, rememberMatch } from "../lobby/matches";

const q = encodeURIComponent;
const at = (id: string, path: string, uid: string | null) =>
  `${config.apiBase()}/matches/${q(id)}${path}${uid ? `?uid=${q(uid)}` : ""}`;

export type Found = { id: string; uid: string | null };

/** The match of a game, from the login's matches or those this browser started. */
export async function findMatch(gameId: string): Promise<Found | null> {
  const { uid } = await resolveSeat(localStorage, gameId);
  const match = (await matchesOf(localStorage, [{ gameId, myUid: uid }]))[gameId];
  return match ? { id: match.id, uid } : null;
}

export const readMatch = ({ id, uid }: Found) => http.api<MatchView>("GET", at(id, "", uid));
export const putBoards = ({ id, uid }: Found, game_number: number, decklist: string) =>
  http.api<MatchView>("PUT", at(id, "/sideboarding", uid), { game_number, decklist });
export const putPlayOrDraw = ({ id, uid }: Found, game_number: number, on_the_play: boolean) =>
  http.api<MatchView>("PUT", at(id, "/play-or-draw", uid), { game_number, on_the_play });
export const nextGame = ({ id, uid }: Found, game_number: number) =>
  http.api<MatchView>("POST", at(id, "/next", uid), { game_number });
export const leave = ({ id, uid }: Found) => http.api<MatchView>("POST", at(id, "/leave", uid));
export const again = ({ id, uid }: Found) => http.api<MatchView>("POST", at(id, "/rematch", uid));
export const readReview = ({ id, uid }: Found, game: number) =>
  http.api<MatchReview>("GET", at(id, `/games/${game}/review`, uid));

/** Our list as registered: what game 1 was played with. Null where this browser
 * holds no seat of game 1. */
export async function registeredList(view: MatchView): Promise<string | null> {
  const first = view.games.find((g) => g.game_number === 1)?.game_id;
  if (!first) return null;
  const uid = savedSeat(localStorage, first)?.uid ?? (await resolveSeat(localStorage, first)).uid;
  if (!uid) return null;
  const game = await http.api<{ decklists?: Record<string, string> | null }>(
    "GET",
    `${config.apiBase()}/games/${q(first)}?include=decklist&uid=${q(uid)}`,
  );
  return game.decklists?.[view.player] ?? null;
}

/** Keeps the seats of the latest game of `view` and goes there. */
export async function enterGame(view: MatchView): Promise<void> {
  const gameId = view.game_id!;
  const uid = view.seat_uid ?? savedSeat(localStorage, gameId)?.uid ?? null;
  // the answer holds no uid of the AI's seat, the list of games does
  const aiUid = uid
    ? await http.api<LobbyGamesResponse>("GET", `${config.lobbyBase()}/games?uids=${q(uid)}`).then(
        (answer) => {
          const game = answer.games.find((g) => g.game_id === gameId);
          return game ? lobby.seatsFromRow(game, uid).aiUid : null;
        },
        () => null,
      )
    : null;
  rememberSeat(localStorage, { gameId, uid, aiUid });
  rememberMatch(localStorage, gameId, view.match_id);
  // The server starts the seat itself; asking again records why it could not.
  if (aiUid) await http.api("POST", `${config.lobbyBase()}/games/${q(gameId)}/ai-seat/start`, { uid: aiUid }).catch(() => null);
  location.assign(gameAddress(gameId));
}
