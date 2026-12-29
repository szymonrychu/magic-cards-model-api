// Seats saved in this browser (`mcm.games.v1` and older), and the seat of a
// signed-in owner as the server knows it.
import type { LobbyGame } from "../api/types";
import { config, http } from "../logic/api";
import { lobby, type SavedGame } from "../logic/lobby";

export const gameAddress = (gameId: string) => `/${encodeURIComponent(gameId)}/`;

export function savedSeat(storage: Storage | null, gameId: string): SavedGame | undefined {
  return lobby.loadSavedGames(storage).find((game) => game.gameId === gameId);
}

export function rememberSeat(storage: Storage | null, seat: SavedGame): void {
  lobby.saveGames(storage, lobby.upsertSavedGame(lobby.loadSavedGames(storage), seat));
}

/** The seat to open `gameId` with: the saved one, else the one the server gives
 * the signed-in owner, else none (a spectator). */
export async function resolveSeat(storage: Storage | null, gameId: string): Promise<SavedGame> {
  let seat = savedSeat(storage, gameId);
  if (!seat?.uid) {
    try {
      const { games } = await http.api<{ games: LobbyGame[] }>("GET", `${config.lobbyBase()}/games`);
      const row = games.find((game) => game.game_id === gameId);
      if (row) {
        const { myUid, aiUid } = lobby.seatsFromRow(row, null);
        seat = { gameId, uid: myUid, aiUid };
      }
    } catch {
      // no answer: spectate
    }
  }
  seat ??= { gameId, uid: null, aiUid: null };
  if (seat.uid) rememberSeat(storage, seat);
  return seat;
}
