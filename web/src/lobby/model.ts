// Pure lobby logic: deck refs and picks, the deck list's filters, the decklist
// as the server reads it, and what a row of the games table may offer.
import type { BundledDeckFacts, OwnDeck } from "../api/schema.gen";
import type { LobbyRow } from "../logic/lobby";
import type { LiveMatch } from "./matches";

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
  /** What statistics group this list by; a pasted list has none here. */
  fingerprint: string | null;
};

/** A list used without saving: each side keeps its own. */
export const PASTED: Record<Side, string> = { me: "pasted", opp: "pasted:opp" };
export const pastedSide = (ref: string): Side | null => (ref === PASTED.me ? "me" : ref === PASTED.opp ? "opp" : null);
export type Pasted = Record<Side, string>;
/** A list of a past game played again that no kept deck holds any more. */
export const AGAIN: Record<Side, string> = { me: "again:me", opp: "again:opp" };
export const AGAIN_KEY = "mcm.again.v1";
export type Again = Partial<Record<Side, { name: string; text: string }>>;

export function loadAgain(storage: Storage | null): Again {
  try {
    return JSON.parse(storage?.getItem(AGAIN_KEY) || "{}") ?? {};
  } catch {
    return {};
  }
}

/** The lists that live in this browser only, by deck ref. */
export const localTexts = (pasted: Pasted, again: Again): Record<string, string> => ({
  [PASTED.me]: pasted.me,
  [PASTED.opp]: pasted.opp,
  ...(again.me && { [AGAIN.me]: again.me.text }),
  ...(again.opp && { [AGAIN.opp]: again.opp.text }),
});
export const PICKS_KEY = "mcm.pick.v1";
export const FORM_KEY = "mcm.form.v1";
export const DRAFTS_KEY = "mcm.drafts.v1";
/** Changes of an own deck not saved yet, on the version `base` of it. */
export type Draft = { name?: string; text?: string; base: string };
/** Both kept from the old lobby, so its picks and pasted list carry over. */
const OLD_PICKS_KEY = "mcm.decks.v1";
export const PASTED_KEYS: Record<Side, string> = { me: "mcm.ownDeck.v1", opp: "mcm.ownDeck.opp.v1" };

const DEFAULTS: Picks = { me: "bundled:boros_energy.txt", opp: "bundled:dimir_control.txt" };

export function deckList(bundled: BundledDeckFacts[], own: OwnDeck[], pasted: Pasted, again: Again = {}): DeckEntry[] {
  const facts = (deck: { colors?: string[]; type?: string | null; cover_card?: string | null }) => ({
    colors: deck.colors ?? [],
    type: deck.type ?? null,
    cover: deck.cover_card ?? null,
  });
  const local = (ref: string, name: string) => ({ ref, name, own: true, colors: [], type: null, cover: null, valid: true, fingerprint: null });
  return [
    ...(["me", "opp"] as const).flatMap((side) => (again[side] ? [local(AGAIN[side], again[side].name)] : [])),
    ...(["me", "opp"] as const)
      .filter((side) => pasted[side].trim())
      .map((side) => local(PASTED[side], side === "me" ? "Pasted list" : "Pasted list, opponent")),
    ...own.map((deck) => ({ ref: `own:${deck.id}`, name: deck.name, own: true, valid: deck.valid, fingerprint: deck.fingerprint, ...facts(deck) })),
    ...bundled.map((deck) => ({
      ref: `bundled:${deck.file}`,
      name: deck.name,
      own: false,
      valid: true,
      fingerprint: deck.fingerprint,
      ...facts(deck),
    })),
  ];
}

/** Whether this device holds a pick of the player's own deck. */
export function hasPick(storage: Storage | null): boolean {
  return loadPicks(storage, { me: "", opp: "" }).me !== "";
}

export function loadPicks(storage: Storage | null, fallback: Picks = DEFAULTS): Picks {
  const read = (key: string): Record<string, string> => {
    try {
      return JSON.parse(storage?.getItem(key) || "{}") ?? {};
    } catch {
      return {};
    }
  };
  const old = read(OLD_PICKS_KEY);
  const fromOld = (side: Side, field: string) => (old[field] ? `bundled:${old[field]}` : fallback[side]);
  const now = read(PICKS_KEY);
  return {
    me: now.me ?? (storage?.getItem(PASTED_KEYS.me) ? PASTED.me : fromOld("me", "#you-bundled")),
    opp: now.opp ?? fromOld("opp", "#ai-bundled"),
  };
}

/** The picked deck. An own deck is never replaced by another; any other that is
 * gone falls back to the default, once the bundled decks are `listed`. */
export function presentPick(decks: DeckEntry[], ref: string, side: Side, listed: boolean): DeckEntry | undefined {
  const found = decks.find((d) => d.ref === ref);
  if (found || ref.startsWith("own:") || !listed) return found;
  return decks.find((d) => d.ref === DEFAULTS[side]) ?? decks[0];
}

export type OwnState = "loading" | "failed" | "anonymous" | "loaded";

/** Why Start waits for a picked deck that is not there. */
export function missingDeck(ref: string, own: OwnState, listFailed: boolean): string {
  if (!ref.startsWith("own:")) return listFailed ? "Could not load the decks." : "Loading the decks...";
  return {
    loading: "Loading your decks...",
    failed: "Could not load your decks.",
    anonymous: "Sign in to use your own deck, or choose another.",
    loaded: "The deck you picked is gone. Choose another.",
  }[own];
}

/** A kept deck with the list that was played, so that it keeps its name and record. */
export const rematchPick = (decks: DeckEntry[], fingerprint: string | null, side: Side) =>
  (fingerprint && decks.find((d) => d.fingerprint === fingerprint)?.ref) || AGAIN[side];

export type DeckFilter = { search: string; color: string; type: string; sort: "name" | "color" | "type" | "won"; up: boolean };

export type Tally = { games: number; wins: number };

/** Under this many games the spec gives no numbers. */
export const ENOUGH_GAMES = 5;

/** Each list's record by fingerprint, so it survives a rename. */
export function records(groups: (Tally & { deck: string | null })[]): Record<string, Tally> {
  return Object.fromEntries(groups.flatMap(({ deck, games, wins }) => (deck === null ? [] : [[deck, { games, wins }]])));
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
    const t = won[deck.fingerprint ?? ""];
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
  /** The best of three this game is one of. */
  match: LiveMatch | null;
};

export const matchText = (match: LiveMatch) => `best of three, game ${match.number}`;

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

/** A model and effort the server lists for an AI seat. */
export type Pair = { model: string; effort: string };

/** What the opponent picker offers: Sonnet, at each of these efforts. */
export const CHOICES = [
  { effort: "high", name: "Thinks hard", about: "Weighs every play before acting, like an opponent at a tournament. Slowest turns." },
  { effort: "medium", name: "Thinks a bit", about: "Stops to think about the big plays, does the rest at a normal pace." },
  { effort: "low", name: "Plays on instinct", about: "Makes the first play that looks good, like a quick casual game. Fastest turns, more mistakes." },
];

/** The listed pair a choice stands for. */
export const listedPair = (pairs: Pair[], effort: string) => pairs.find((p) => p.model.includes("sonnet") && p.effort === effort);

/** Among the pairs that have a choice: the last one, else at high, else the first. */
export const chosenPair = (pairs: Pair[], last?: Pair): Pair | undefined => {
  const shown = CHOICES.flatMap(({ effort }) => listedPair(pairs, effort) ?? []);
  return shown.find((p) => p.model === last?.model && p.effort === last?.effort) ?? listedPair(pairs, "high") ?? pairs.find((p) => shown.includes(p));
};

/** A running game's opponent in the picker's words. */
export function opponentName(model: string, effort: string | null): string {
  const name = (CHOICES.find((c) => c.effort === (effort ?? "high")) ?? CHOICES[0]).name;
  return model.includes("opus") ? `Opus, ${name}` : name;
}
