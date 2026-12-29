import type { PastGamesResponse, StatisticsResponse } from "../api/schema.gen";

export type PastGame = PastGamesResponse["results"][number];
export type Deck = PastGamesResponse["decks"][number];
export type Statistics = StatisticsResponse;
export type Tally = { games: number; wins: number };
export type Filters = { deck: string; opponentDeck: string; days: string; outcome: string };

export const NO_FILTERS: Filters = { deck: "", opponentDeck: "", days: "", outcome: "" };
/** Under this many games no percentage is shown. */
export const MIN_GAMES = 5;

export function query(filters: Filters, extra: Record<string, number> = {}) {
  const params = new URLSearchParams();
  const named = { deck: filters.deck, opponent_deck: filters.opponentDeck, days: filters.days, outcome: filters.outcome };
  for (const [key, value] of Object.entries(named)) if (value) params.set(key, value);
  for (const [key, value] of Object.entries(extra)) params.set(key, String(value));
  return params.toString();
}

export const percent = (share: number) => Math.round(share * 100);
export const rate = (tally: Tally) => (tally.games < MIN_GAMES ? null : percent(tally.wins / tally.games));
export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : word.endsWith("ch") ? "es" : "s"}`;

/** Names the decks of a list of fingerprints; equal names get the list's fingerprint. */
export function deckNamer(decks: Array<{ deck: string | null; name: string | null }>) {
  const base = (deck: string | null, name: string | null) =>
    name ?? (deck ? `Own list ${deck.slice(0, 6)}` : "Unknown deck");
  const keys = new Map<string, Set<string>>();
  for (const d of decks) {
    if (d.deck && d.name) keys.set(d.name, (keys.get(d.name) ?? new Set()).add(d.deck));
  }
  return (deck: string | null, name: string | null = null) => {
    const found = name ?? decks.find((d) => d.deck === deck)?.name ?? null;
    const label = base(deck, found);
    return deck && found && (keys.get(found)?.size ?? 0) > 1 ? `${label} (${deck.slice(0, 4)})` : label;
  };
}

export type MatchRow = {
  key: string;
  /** Oldest first. */
  games: PastGame[];
  result: "Won" | "Lost" | "Level" | "Drawn" | "Abandoned" | "Running";
  score: string;
  /** As the server knows the whole match; null for a single game. */
  match: PastGame["match"];
};

function summary(key: string, games: PastGame[], split: boolean): MatchRow {
  const match = games[0].match ?? null;
  // a row of one game of a match shows that game's result; the match is named beside it
  if (match && !split) {
    const result =
      match.status === "running" ? "Running" : match.status === "abandoned" ? "Abandoned" : match.wins > match.losses ? "Won" : "Lost";
    return { key, games, match, result, score: `${match.wins}-${match.losses}` };
  }
  const count = (outcome: string) => games.filter((g) => g.outcome === outcome).length;
  const won = count("won");
  const lost = count("lost");
  const counted = games.length - count("abandoned");
  const several = games.length > 1;
  const result = !counted
    ? "Abandoned"
    : won > lost
      ? "Won"
      : lost > won
        ? "Lost"
        : several
          ? "Level"
          : "Drawn";
  return { key, games, match, result, score: several && counted ? `${won}-${lost}` : "" };
}

/** One row per match, newest first. `games` is newest first. With `more` to
 * load, a match whose first game is not here yet waits for it, so that no row
 * ever shows part of a score. `split` keeps every game on its own row, for a
 * list the server has cut by outcome. */
export function matchRows(games: PastGame[], more: boolean, split = false): MatchRow[] {
  const groups = new Map<string, PastGame[]>();
  for (const game of games) {
    const key = (!split && game.match_id) || game.game_id;
    groups.set(key, [game, ...(groups.get(key) ?? [])]);
  }
  return [...groups]
    .filter(([, found]) => split || !more || !found[0].match_id || (found[0].game_number ?? 1) <= 1)
    .map(([key, found]) => summary(key, found, split));
}

const day = (date: Date) => Date.UTC(date.getFullYear(), date.getMonth(), date.getDate());
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function when(iso: string, now = new Date()) {
  const date = new Date(iso);
  const ago = Math.round((day(now) - day(date)) / 86_400_000);
  if (ago === 0) return "today";
  if (ago === 1) return "yesterday";
  const year = date.getFullYear() === now.getFullYear() ? "" : ` ${date.getFullYear()}`;
  return `${date.getDate()} ${MONTHS[date.getMonth()]}${year}`;
}

/** The label of each step of `over_time`: months over all time, else the first day. */
export function bucketLabels(starts: string[], days: string) {
  const dates = starts.map((s) => new Date(s));
  if (days) return dates.map((d) => `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`);
  const years = new Set(dates.map((d) => d.getUTCFullYear())).size > 1;
  return dates.map((d) => `${MONTHS[d.getUTCMonth()]}${years ? ` ${String(d.getUTCFullYear()).slice(2)}` : ""}`);
}
