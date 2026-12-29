import * as raw from "../../../ui/lobby_model.js";
import type { Places } from "../api/schema.gen";
import type { LobbyGame } from "../api/types";

export type SavedGame = { gameId: string; uid: string | null; aiUid: string | null; endedAt?: string };
export type LobbyRow = {
  gameId: string;
  opponent: string | null;
  turn: number | null;
  phase: string | null;
  over: boolean;
  archived: boolean;
  myUid: string | null;
  aiUid: string | null;
};

export const lobby = raw as unknown as {
  shortGameId(gameId: string): string;
  /** `waiting` puts the time a buddy takes into `detail`. */
  waitPopupModel(places: Places, waiting?: boolean): { text: string; detail: string };
  relativeTime(iso: string, now?: number): string;
  seatEntry(seat: { username: string; decklistText: string; ai: boolean; buddy?: boolean }): object;
  seatsFromRow(row: LobbyGame, savedUid: string | null): { me: string | null; myUid: string | null; aiUid: string | null };
  lobbyViewModel(games: LobbyGame[], saved: SavedGame[]): LobbyRow[];
  loadSavedGames(storage: Storage | null): SavedGame[];
  saveGames(storage: Storage | null, list: SavedGame[]): void;
  upsertSavedGame(list: SavedGame[], entry: SavedGame): SavedGame[];
  dropSavedGame(list: SavedGame[], gameId: string): SavedGame[];
};
