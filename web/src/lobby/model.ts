// Pure lobby logic: deck refs and picks, the deck list's filters, the decklist
// as the server reads it, and what a row of the games table may offer.
import type { BundledDeckFacts, OwnDeck } from "../api/schema.gen";
import type { LobbyRow } from "../logic/lobby";

export type Side = "me" | "opp";
export type Picks = Record<Side, string>;

export type DeckEntry = {
  ref: string;
  name: string;
  own: boolean;
  colors: string[];
  type: string | null;
  cover: string | null;
  valid: boolean;
};

export const PASTED = "pasted";
export const PICKS_KEY = "mcm.pick.v1";
/** Both kept from the old lobby, so its picks and pasted list carry over. */
const OLD_PICKS_KEY = "mcm.decks.v1";
export const PASTED_KEY = "mcm.ownDeck.v1";

const DEFAULTS: Picks = { me: "bundled:boros_energy.txt", opp: "bundled:dimir_control.txt" };

export function deckList(bundled: BundledDeckFacts[], own: OwnDeck[], pasted: string): DeckEntry[] {
  const facts = (deck: { colors?: string[]; type?: string | null; cover_card?: string | null }) => ({
    colors: deck.colors ?? [],
    type: deck.type ?? null,
    cover: deck.cover_card ?? null,
  });
  return [
    ...(pasted.trim()
      ? [{ ref: PASTED, name: "Pasted list", own: true, colors: [], type: null, cover: null, valid: true }]
      : []),
    ...own.map((deck) => ({ ref: `own:${deck.id}`, name: deck.name, own: true, valid: deck.valid, ...facts(deck) })),
    ...bundled.map((deck) => ({
      ref: `bundled:${deck.file}`,
      name: deck.name,
      own: false,
      valid: true,
      ...facts(deck),
    })),
  ];
}

export function loadPicks(storage: Storage | null): Picks {
  const read = (key: string): Record<string, string> => {
    try {
      return JSON.parse(storage?.getItem(key) || "{}") ?? {};
    } catch {
      return {};
    }
  };
  const old = read(OLD_PICKS_KEY);
  const fromOld = (side: Side, field: string) => (old[field] ? `bundled:${old[field]}` : DEFAULTS[side]);
  const now = read(PICKS_KEY);
  return {
    me: now.me ?? (storage?.getItem(PASTED_KEY) ? PASTED : fromOld("me", "#you-bundled")),
    opp: now.opp ?? fromOld("opp", "#ai-bundled"),
  };
}

/** A pick whose deck is gone falls back to the default, else the first deck. */
export function presentPick(decks: DeckEntry[], ref: string, side: Side): DeckEntry | undefined {
  return decks.find((d) => d.ref === ref) ?? decks.find((d) => d.ref === DEFAULTS[side]) ?? decks[0];
}

export type DeckFilter = { search: string; color: string; type: string; sort: "name" | "color" | "type" | "won"; up: boolean };

export type Tally = { games: number; wins: number };

/** Under this many games the spec gives no numbers. */
export const ENOUGH_GAMES = 5;

/** The statistics group equal lists and name each group, so a deck's record is
 * the sum of the groups that carry its name. */
export function records(groups: (Tally & { name: string | null })[]): Record<string, Tally> {
  const found: Record<string, Tally> = {};
  for (const { name, games, wins } of groups) {
    if (name === null) continue;
    const sum = found[name] ?? { games: 0, wins: 0 };
    found[name] = { games: sum.games + games, wins: sum.wins + wins };
  }
  return found;
}

export function recordText(tally: Tally | undefined, long = false): string {
  if (!tally?.games) return "no games";
  if (tally.games < ENOUGH_GAMES) return "not enough games";
  const { wins, games } = tally;
  return long ? `Won ${wins} of ${games} games (${Math.round((wins / games) * 100)}%)` : `${wins} of ${games}`;
}

/** The server's words about a deck problem, without its internals. */
export function problemText({ card, message }: { card?: string | null; message: string }): string {
  if (card) {
    if (/no card matching/.test(message)) return `No card is named ${card}.`;
    if (/validation error/.test(message)) return `${card} can not be read as a card.`;
    if (/Scryfall/.test(message)) return `${card} could not be looked up. Try again later.`;
  }
  const line = /^(unrecognised decklist line|decklist line) ?:? (['"])(.*)\2(?:: (.*))?$/.exec(message);
  if (line) return `This line can not be read: "${line[3]}"${line[4] ? ` (${line[4]})` : ""}.`;
  return message.replaceAll("not_legal", "not legal");
}

export function filterDecks(decks: DeckEntry[], filter: DeckFilter, won: Record<string, Tally> = {}): DeckEntry[] {
  // decks without enough games sort below every rate
  const rate = (deck: DeckEntry) => {
    const t = won[deck.name];
    return t && t.games >= ENOUGH_GAMES ? t.wins / t.games : -1;
  };
  const key = (deck: DeckEntry) =>
    filter.sort === "color" ? deck.colors.join("") : filter.sort === "type" ? (deck.type ?? "") : deck.name;
  const wanted = filter.search.trim().toLowerCase();
  return decks
    .filter((d) => d.name.toLowerCase().includes(wanted))
    .filter((d) => !filter.color || (filter.color === "C" ? d.colors.length === 0 : d.colors.includes(filter.color)))
    .filter((d) => !filter.type || d.type === filter.type)
    .sort((a, b) => (filter.up ? 1 : -1) * (filter.sort === "won" ? rate(a) - rate(b) : key(a).localeCompare(key(b))));
}

export type Entry = { count: number; name: string };

/** The mainboard and sideboard as the server's parser splits them; a line it
 * would refuse is left out here and named by the check. */
export function parseDeck(text: string): { main: Entry[]; side: Entry[] } {
  const main = new Map<string, number>();
  const side = new Map<string, number>();
  let board = main;
  let seen = false;
  for (const raw of text.split("\n")) {
    let line = raw.trim();
    if (!line || line.startsWith("#") || line.startsWith("//")) {
      if (!line && seen) board = side;
      continue;
    }
    seen = true;
    const header = /^(deck|sideboard)\s*:?$/i.exec(line);
    if (header) {
      board = header[1].toLowerCase() === "sideboard" ? side : main;
      continue;
    }
    let target = board;
    const prefixed = /^sb:\s*(.*)$/i.exec(line);
    if (prefixed) {
      line = prefixed[1].trim();
      target = side;
    }
    const match = /^(\d+)x?\s+(.+?)(?:\s+\[[^\]]*\](?:\s+\S+)?)?$/i.exec(line);
    if (match) target.set(match[2], (target.get(match[2]) ?? 0) + Number(match[1]));
  }
  const list = (board: Map<string, number>) => [...board].map(([name, count]) => ({ count, name }));
  return { main: list(main), side: list(side) };
}

export const total = (entries: Entry[]) => entries.reduce((n, e) => n + e.count, 0);

export type Facts = { type_line: string; cmc: number; image: string | null; large?: string | null };

const COLUMNS = ["MV 0", "MV 1", "MV 2", "MV 3", "MV 4", "MV 5+", "Lands", "Other"] as const;

/** The mainboard in columns by mana value, and the spell curve from 0 to 5+. */
export function stacks(main: Entry[], facts: Record<string, Facts | null>) {
  const columns = new Map<string, Entry[]>();
  const curve = [0, 0, 0, 0, 0, 0];
  for (const entry of main) {
    const card = facts[entry.name];
    const land = card?.type_line.split("//")[0].includes("Land");
    const value = card ? Math.min(5, Math.floor(card.cmc)) : null;
    if (value !== null && !land) curve[value] += entry.count;
    const column = !card ? "Other" : land ? "Lands" : COLUMNS[value!];
    columns.set(column, [...(columns.get(column) ?? []), entry]);
  }
  return {
    columns: COLUMNS.filter((c) => columns.has(c)).map((title) => ({ title, cards: columns.get(title)! })),
    curve,
  };
}

export type GameState = "pending" | "playing" | "recording" | "over" | "unopenable";
export type GameRow = LobbyRow & {
  unloadable: string | null;
  postGameWork: boolean;
  createdAt: string | null;
  model: string | null;
  effort: string | null;
  activePlayer: string | null;
  /** Both deck names, where the server tells them: to the owner only. */
  myDeck: string | null;
  theirDeck: string | null;
};

export const gameTitle = (row: GameRow) =>
  row.myDeck || row.theirDeck
    ? `${row.myDeck ?? "my deck"} vs ${row.theirDeck ?? row.opponent ?? "?"}`
    : `vs ${row.opponent ?? "(unknown)"}`;

export function gameWhere(row: GameRow): string {
  if (!row.turn) return "";
  const phase = row.phase ? `, ${row.phase.replaceAll("_", " ").toLowerCase()}` : "";
  const whose = !row.over && row.activePlayer ? `, ${row.activePlayer === row.opponent ? `${row.opponent}'s` : "your"} turn` : "";
  return `turn ${row.turn}${phase}${whose}`;
}

export function gameState(row: GameRow): GameState {
  if (row.unloadable) return "unopenable";
  if (row.over) return row.postGameWork ? "recording" : "over";
  return row.turn === 0 ? "pending" : "playing";
}
