// Every request of the lobby, and the two things it does with a new or ended game.
import type {
  BundledDeckFacts,
  DeckValidation,
  LobbyGamesResponse,
  MatchView,
  NewUiGameResponse,
  OwnDeck,
  Places,
  SeatPairsResponse,
  PastGamesResponse, StatisticsResponse,
} from "../api/schema.gen";
import type { LobbyGame } from "../api/types";
import { rememberSeat } from "../game/seats";
import { config, http } from "../logic/api";
import { lobby } from "../logic/lobby";
import { matchesOf, rememberMatch } from "./matches";
import { records, type Facts, type GameRow, type Pair, type Tally } from "./model";

export type Http = <T>(method: string, path: string, body?: unknown) => Promise<T>;
export type ApiError = Error & { status?: number; detail?: unknown };

const call: Http = (method, path, body) => http.api(method, path, body);
const api = () => config.apiBase();
const lobbyApi = () => config.lobbyBase();
const q = encodeURIComponent;

export const bundledDecks = () => call<{ decks: BundledDeckFacts[] }>("GET", `${api()}/deck-facts`).then((r) => r.decks);

/** Null without a login: the server keeps decks per login only. */
export async function ownDecks(): Promise<OwnDeck[] | null> {
  try {
    return (await call<{ decks: OwnDeck[] }>("GET", `${api()}/me/decks`)).decks;
  } catch (e) {
    if ((e as ApiError).status === 404) return null;
    throw e;
  }
}

/** Each deck's record by name, in one request; null without a login. */
export async function deckRecords(): Promise<Record<string, Tally> | null> {
  try {
    return records((await call<StatisticsResponse>("GET", `${api()}/me/statistics`)).by_deck);
  } catch (e) {
    if ((e as ApiError).status === 404) return null;
    throw e;
  }
}

export const ownDeck = (id: string) => call<OwnDeck>("GET", `${api()}/me/decks/${q(id)}`);
export const createDeck = (name: string, text: string) => call<OwnDeck>("POST", `${api()}/me/decks`, { name, text });
export const changeDeck = (id: string, name: string, text: string, updated_at: string) =>
  call<OwnDeck>("PUT", `${api()}/me/decks/${q(id)}`, { name, text, updated_at });
export const copyDeck = (id: string) => call<OwnDeck>("POST", `${api()}/me/decks/${q(id)}/copy`, {});
export const deleteDeck = (id: string) => call<unknown>("DELETE", `${api()}/me/decks/${q(id)}`);
export const bundledText = (file: string) => call<{ text: string }>("GET", `${api()}/decks/${q(file)}`).then((r) => r.text);
export const checkDeck = (text: string) => call<DeckValidation>("POST", `${api()}/decks/validate`, { text });

export const coverUrl = (name: string) => `${api()}/card-art?name=${q(name)}&size=art_crop`;

/** The deck of the newest result; null without one or without a login. */
export async function lastDeck(): Promise<string | null> {
  try {
    const { results } = await call<PastGamesResponse>("GET", `${api()}/me/results?limit=1`);
    return results[0]?.deck.deck ?? null;
  } catch (e) {
    if ((e as ApiError).status === 404) return null;
    throw e;
  }
}

const facts = new Map<string, Promise<Facts | null>>();

export function cardFacts(name: string): Promise<Facts | null> {
  let found = facts.get(name);
  if (!found) {
    found = call<{ ok: boolean; card?: { type_line: string; cmc: number }; images?: Record<string, string> }>(
      "GET",
      `${api()}/cards?name=${q(name)}`,
    ).then(
      (answer) =>
        answer.card
          ? {
              type_line: answer.card.type_line,
              cmc: answer.card.cmc,
              image: answer.images?.normal ?? null,
              large: answer.images?.large ?? null,
            }
          : null,
      () => {
        facts.delete(name);
        return null;
      },
    );
    facts.set(name, found);
  }
  return found;
}

export const places = (buddy: boolean) => call<Places>("GET", `${lobbyApi()}/places${buddy ? "?buddy=true" : ""}`);
export const seatPairs = () => call<SeatPairsResponse>("GET", `${lobbyApi()}/seat-pairs`);

export async function games(storage: Storage | null): Promise<GameRow[]> {
  const saved = lobby.loadSavedGames(storage);
  const uids = [...new Set(saved.flatMap((g) => [g.uid, g.aiUid]).filter(Boolean))].join(",");
  const answer = await call<{ games: LobbyGame[] }>("GET", `${lobbyApi()}/games${uids ? `?uids=${q(uids)}` : ""}`);
  // ended games are History's; they stay saved for it
  const rows = (lobby.lobbyViewModel(answer.games, saved) as GameRow[]).filter((row) => !row.archived);
  const matches = rows.length ? await matchesOf(storage, rows) : {};
  return rows.map((row) => {
      const game = answer.games.find((g) => g.game_id === row.gameId)!;
      const me = game.players.find((p) => p !== row.opponent);
      return {
        ...row,
        activePlayer: game.active_player ?? null,
        myDeck: (me && game.decks?.[me]) || null,
        theirDeck: (row.opponent && game.decks?.[row.opponent]) || null,
        match: matches[row.gameId] ?? null,
      };
  });
}

const drop = (row: GameRow) => call<unknown>("DELETE", `${lobbyApi()}/games/${row.gameId}?uid=${q(row.myUid ?? "")}`);

/** The saved entry is kept, stamped, so that the game can still be reviewed. */
export async function endGame(storage: Storage | null, row: GameRow): Promise<void> {
  await drop(row);
  const saved = lobby.loadSavedGames(storage);
  const entry = saved.find((g) => g.gameId === row.gameId);
  lobby.saveGames(
    storage,
    lobby.upsertSavedGame(saved, {
      ...entry,
      gameId: row.gameId,
      uid: entry?.uid || row.myUid,
      aiUid: entry?.aiUid || row.aiUid,
      opponent: row.opponent,
      model: row.model,
      effort: row.effort,
      turn: row.turn,
      endedAt: new Date().toISOString(),
    } as Parameters<typeof lobby.upsertSavedGame>[1]),
  );
}

export async function forgetGame(storage: Storage | null, row: GameRow): Promise<void> {
  try {
    await drop(row);
  } catch (e) {
    if ((e as ApiError).status !== 404) throw e;
  }
  lobby.saveGames(storage, lobby.dropSavedGame(lobby.loadSavedGames(storage), row.gameId));
}

export type Start = {
  me: { name: string; deckId?: string; text?: string };
  opp: { name: string; deckId?: string; text?: string };
  buddy: boolean;
  bo3?: boolean;
  seed: string;
  /** The AI's model and effort; the server picks without. */
  pair?: Pair;
};

/** Creates the game against the AI, or a best of three and its first game,
 * keeps the seats and answers the game's id. */
export async function startGame(storage: Storage | null, start: Start, request: Http = call): Promise<string> {
  const player = (seat: Start["me"]) => (seat.deckId ? { deck_id: seat.deckId } : { decklist_text: seat.text });
  const seed = Number.parseInt(start.seed, 10);
  const body = {
    players: [
      { username: start.me.name, ai: false, ...player(start.me), ...(start.buddy && { buddy: true }) },
      { username: start.opp.name, ai: true, ...player(start.opp), ...start.pair },
    ],
    ...(Number.isNaN(seed) ? {} : { seed }),
  };
  let gameId: string;
  let uid: string;
  let aiUid: string | null;
  if (start.bo3) {
    const made = await request<MatchView>("POST", `${api()}/matches`, body);
    gameId = made.game_id!;
    uid = made.seat_uid!;
    // the answer holds no uid of the AI's seat, the list of games does
    aiUid = await request<LobbyGamesResponse>("GET", `${lobbyApi()}/games?uids=${q(uid)}`).then(
      (answer) => {
        const game = answer.games.find((g) => g.game_id === gameId);
        return game ? lobby.seatsFromRow(game, uid).aiUid : null;
      },
      () => null,
    );
    rememberMatch(storage, gameId, made.match_id);
  } else {
    const created = await request<NewUiGameResponse>("POST", `${lobbyApi()}/games`, body);
    gameId = created.game_id;
    uid = created.seat_uids[start.me.name];
    aiUid = created.seat_uids[start.opp.name];
  }
  rememberSeat(storage, { gameId, uid, aiUid });
  // The server starts the seat itself; asking again records why it could not.
  if (aiUid) await request("POST", `${lobbyApi()}/games/${gameId}/ai-seat/start`, { uid: aiUid }).catch(() => null);
  return gameId;
}
