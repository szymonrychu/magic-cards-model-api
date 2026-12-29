import type { MatchView } from "../api/schema.gen";
import { parseDeck, total, type Entry } from "../lobby/model";

export type Boards = { main: Entry[]; side: Entry[] };
export type Zone = keyof Boards;

/** One copy of `name` from `from` to the other board. */
export function move(boards: Boards, name: string, from: Zone): Boards {
  const to: Zone = from === "main" ? "side" : "main";
  if (!boards[from].some((e) => e.name === name)) return boards;
  const less = boards[from].flatMap((e) => (e.name !== name ? [e] : e.count > 1 ? [{ ...e, count: e.count - 1 }] : []));
  const more = boards[to].some((e) => e.name === name)
    ? boards[to].map((e) => (e.name === name ? { ...e, count: e.count + 1 } : e))
    : [...boards[to], { name, count: 1 }];
  return { ...boards, [from]: less, [to]: more };
}

export function deckText({ main, side }: Boards): string {
  const lines = (entries: Entry[]) => entries.map((e) => `${e.count} ${e.name}`);
  return [...lines(main), ...(side.length ? ["", "Sideboard", ...lines(side)] : [])].join("\n");
}

const cards = ({ main, side }: Boards) => {
  const found = new Map<string, number>();
  for (const e of [...main, ...side]) found.set(e.name, (found.get(e.name) ?? 0) + e.count);
  return [...found].map(([name, count]) => `${count} ${name}`).sort().join("\n");
};

export const sameBoards = (a: Boards, b: Boards) =>
  cards({ main: a.main, side: [] }) === cards({ main: b.main, side: [] }) &&
  cards({ main: a.side, side: [] }) === cards({ main: b.side, side: [] });

/** Why the next game can not start with these boards, or nothing. */
export function illegal({ main, side }: Boards): string {
  if (total(main) < 60) return `The main deck has ${total(main)} cards, it needs at least 60.`;
  if (total(side) > 15) return `The sideboard has ${total(side)} cards, it may have 15.`;
  return "";
}

/** One key per match, so that two running matches keep their own lists. */
export const boardKey = (match: string) => `mcm.board.v1.${match}`;
type Draft = { game: number; text: string };

export function keepDraft(storage: Storage, match: string, game: number, text: string): void {
  try {
    storage.setItem(boardKey(match), JSON.stringify({ game, text } satisfies Draft));
  } catch {
    // no storage: a reload starts from the server's list
  }
}

/** The boards to show: the unfinished ones of this game, else the server's. A
 * kept list of other cards is dropped. */
export function loadBoards(storage: Storage, match: string, game: number, served: string): Boards {
  const list = parseDeck(served);
  try {
    const draft = JSON.parse(storage.getItem(boardKey(match)) ?? "null") as Draft | null;
    if (draft?.game === game) {
      const kept = parseDeck(draft.text);
      if (cards(kept) === cards(list)) return kept;
    }
  } catch {
    // unreadable: as if nothing was kept
  }
  return list;
}

/** How many copies of each card the main deck has gained against `registered`;
 * less than none for cards taken out. */
export function mainChanges(registered: Boards, now: Boards): Map<string, number> {
  const found = new Map<string, number>();
  for (const e of now.main) found.set(e.name, (found.get(e.name) ?? 0) + e.count);
  for (const e of registered.main) found.set(e.name, (found.get(e.name) ?? 0) - e.count);
  return new Map([...found].filter(([, n]) => n));
}

export function changeLine(changes: Map<string, number>): string {
  const list = (sign: number) =>
    [...changes].filter(([, n]) => n * sign > 0).map(([name, n]) => `${n * sign} ${name}`).join(", ");
  const [into, out] = [list(1), list(-1)];
  return [into && `In: ${into}.`, out && `Out: ${out}.`].filter(Boolean).join(" ");
}

type Opening = Pick<MatchView, "chooser" | "player" | "opponent" | "games" | "ai_answer" | "opponent_on_the_play">;

/** What the opponent's side of "who goes first" says, without a word on its cards. */
export function opening(view: Opening): string {
  const them = view.opponent;
  if (view.chooser === null) return "Who goes first is random.";
  if (view.chooser === view.player) {
    // a drawn game leaves the choice with the loser of the one before
    const lost = [...view.games].reverse().find((g) => g.outcome === "lost");
    return `You lost game ${lost?.game_number}, so you choose.`;
  }
  if (view.opponent_on_the_play === true) return `${them} chose to play: it goes first.`;
  if (view.opponent_on_the_play === false) return `${them} chose to draw: you go first.`;
  return view.ai_answer === "awaited" ? `${them} chooses play or draw.` : `${them} goes first.`;
}

const stillAwaited = (error: unknown) => {
  const e = error as { status?: number; detail?: unknown };
  return e.status === 409 && JSON.stringify(e.detail ?? "").includes("ai_answer_awaited");
};

export type Started =
  | { game: MatchView }
  | { waiting: true }
  | { error: unknown; view: MatchView | null };

/** Stores our list and, unless the AI's answer is still `awaited`, starts the
 * next game. After an error the match is read again: a lost answer, or another
 * window, may have started the game already. */
export async function startNext(
  requests: { put: () => Promise<unknown>; next: () => Promise<MatchView>; read: () => Promise<MatchView> },
  awaited: boolean,
): Promise<Started> {
  try {
    await requests.put();
    if (awaited) return { waiting: true };
    return { game: await requests.next() };
  } catch (error) {
    if (stillAwaited(error)) return { waiting: true };
    const view = await requests.read().catch(() => null);
    return view?.status === "playing" ? { game: view } : { error, view };
  }
}
