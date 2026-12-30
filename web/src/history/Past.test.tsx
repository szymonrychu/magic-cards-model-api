// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { SEND_MS } from "../game/controller";
import { chosenPair } from "../lobby/model";
import { MatchList } from "./parts";
import { NO_FILTERS, type PastGame } from "./model";
import type { PastGames } from "./hooks";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
afterEach(async () => {
  await act(async () => root?.unmount());
  document.body.innerHTML = "";
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const id = (n: number) => String(n).repeat(32);
const game = (n: number, over: Partial<PastGame> = {}) =>
  ({
    game_id: id(n),
    match_id: null,
    game_number: null,
    match: null,
    deck: { deck: "d", name: "Mine" },
    opponent_deck: { deck: "o", name: "Theirs" },
    outcome: "won",
    player: "me",
    opponent: "ai",
    turns: 5,
    finished_at: "2026-01-02T03:04:05Z",
    ...over,
  }) as PastGame;
const inMatch = (n: number, number: number, status: "running" | "finished") =>
  game(n, { match_id: `m${status}`, game_number: number, match: { best_of: 3, wins: 2, losses: 0, status } });

async function open(results: PastGame[]) {
  if (!HTMLDialogElement.prototype.showModal) {
    HTMLDialogElement.prototype.showModal = () => {};
    HTMLDialogElement.prototype.close = () => {};
  }
  const past = { data: { results, total: results.length, decks: [], opponentDecks: [], filters: NO_FILTERS } };
  const element = document.body.appendChild(document.createElement("div"));
  root = createRoot(element);
  await act(async () => root!.render(<MatchList past={past as unknown as PastGames} filters={NO_FILTERS} />));
  const rows = [...element.querySelectorAll("[data-testid=past-row]")];
  const review = async (row: Element) => {
    await act(async () => [...row.querySelectorAll("button")].find((b) => b.textContent === "Review")!.click());
    await act(async () => void (await new Promise((done) => setTimeout(done))));
    return row.querySelector("dialog")!.textContent;
  };
  return { rows, review };
}

const links = (row: Element) => [...row.querySelectorAll("a")].map((a) => a.getAttribute("href"));

test("every game of a past row can be replayed, but none while its match runs", async () => {
  const { rows } = await open([game(1), inMatch(3, 2, "finished"), inMatch(2, 1, "finished"), inMatch(4, 1, "running")]);
  expect(rows.map(links)).toEqual([[`/${id(1)}/replay`], [`/${id(2)}/replay`, `/${id(3)}/replay`], []]);
});

test("Review loads the text when pressed, and says when there is none", async () => {
  const asked: string[] = [];
  vi.stubGlobal("fetch", async (input: string) => {
    const path = new URL(input, "http://localhost").pathname;
    asked.push(path);
    const json = (body: unknown) => new Response(JSON.stringify(body));
    if (path.endsWith("/games/1/review")) return json({ text: "Mulligan more.", failed: false });
    if (path.endsWith(`/games/${id(1)}/review`))
      return json({ entries: [], ai_review_failures: [] });
    return json({ games: [] });
  });
  const { rows, review } = await open([game(1), inMatch(2, 1, "running")]);
  expect(asked.filter((path) => path.endsWith("/review"))).toEqual([]);
  expect(await review(rows[1])).toContain("Mulligan more.");
  expect(await review(rows[0])).toContain("There is no review of this game.");
});

test("a single game's record gives the player's own review, or says it failed", async () => {
  const said = (player: string, text: string, seq: number) => ({ seq, action: "ai_review", detail: { player, text } });
  vi.stubGlobal("fetch", async (input: string) => {
    const path = new URL(input, "http://localhost").pathname;
    const record = path.includes(id(1))
      ? { entries: [said("ai", "I held the counter.", 1), said("me", "Attack earlier.", 2)], ai_review_failures: [] }
      : { entries: [said("ai", "I held the counter.", 1)], ai_review_failures: [{ player: "me" }] };
    return new Response(JSON.stringify(path.endsWith("/review") ? record : { games: [] }));
  });
  const { rows, review } = await open([game(1), game(2)]);
  const first = await review(rows[0]);
  expect(first).toContain("Attack earlier.");
  expect(first).not.toContain("I held the counter.");
  expect(await review(rows[1])).toContain("No review of this game could be written.");
});

const LISTED = [{ model: "claude-sonnet-5", effort: "high" }];
const PAST_PAIR = { model: "claude-opus-5-5", effort: "medium" };

type Server = { post?: (n: number) => Response | Promise<Response>; games?: () => object[] };

async function rematched(refusal?: object, server: Server = {}) {
  const posted: { players: object[] }[] = [];
  vi.stubGlobal("fetch", async (input: string, init?: RequestInit) => {
    const path = new URL(input, "http://localhost").pathname;
    const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
    if (path.endsWith(`/me/results/${id(1)}`))
      return json({ player: "me", opponent: "claude", opponent_ai: true, buddy: true, decklist: "4 Mine", opponent_decklist: "4 Theirs", closed: null });
    if (path.endsWith("/seat-pairs")) return json({ pairs: LISTED, sessions: true });
    if (path.endsWith("/me/decks")) return json({ decks: [] });
    if (path.endsWith("/lobby/games") && init?.method === "POST") {
      posted.push(JSON.parse(init.body as string));
      if (server.post) return server.post(posted.length);
      return refusal ? json({ detail: refusal }, 409) : json({ game_id: "n", seat_uids: { me: "a", claude: "b" } });
    }
    if (path.endsWith("/lobby/games")) return json({ games: server.games?.() ?? [] });
    return json({});
  });
  const assign = vi.fn();
  vi.stubGlobal("location", { ...window.location, assign });
  const { rows } = await open([game(1, { ai_model: PAST_PAIR.model, ai_effort: PAST_PAIR.effort })]);
  const press = async (label: string) => {
    await act(async () => [...rows[0].querySelectorAll("button")].find((b) => b.textContent === label)!.click());
    await act(async () => void (await new Promise((done) => setTimeout(done))));
  };
  await press("Rematch");
  expect(posted).toEqual([]);
  await press("Start it?");
  return { row: rows[0], posted, assign, press };
}

test("Rematch of a single game asks, then starts it with the lobby's choice of AI, not the past pair", async () => {
  const { posted, assign } = await rematched();
  expect(posted).toEqual([
    {
      players: [
        { username: "me", ai: false, decklist_text: "4 Mine", buddy: true },
        { username: "claude", ai: true, decklist_text: "4 Theirs", ...chosenPair(LISTED, PAST_PAIR) },
      ],
    },
  ]);
  expect(assign).toHaveBeenCalledWith("/n/");
});

test("a rematch the server refuses says why in its row", async () => {
  const { row, assign } = await rematched({ reason: "pool_full", free: 0 });
  expect(row.querySelector("[role=alert]")!.textContent).not.toBe("");
  expect(assign).not.toHaveBeenCalled();
});

const made = () => new Response(JSON.stringify({ game_id: "n", seat_uids: { me: "a", claude: "b" } }));

test("a second Rematch while the first is still on its way starts no second game", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let answer = () => {};
  const late = new Promise<Response>((done) => (answer = () => done(made())));
  const { row, posted, assign, press } = await rematched(undefined, { post: (n) => (n === 1 ? late : made()) });
  await act(async () => void (await vi.advanceTimersByTimeAsync(SEND_MS)));
  expect(row.querySelector("[role=alert]")!.textContent).toBe("No answer. Try again.");
  await press("Rematch");
  await press("Start it?");
  await act(async () => answer());
  await act(async () => void (await vi.advanceTimersByTimeAsync(10)));
  expect(posted).toHaveLength(1);
  expect(assign.mock.calls).toEqual([["/n/"]]);
});

test("after a refusal the next Rematch starts a game and opens no other one", async () => {
  let games: object[] = [];
  const refused = () => new Response(JSON.stringify({ detail: { reason: "pool_full", free: 0 } }), { status: 409 });
  const { posted, assign, press } = await rematched(undefined, { post: (n) => (n === 1 ? refused() : made()), games: () => games });
  // started elsewhere meanwhile, against the same opponent
  games = [{ game_id: "other", players: ["me", "claude"], is_over: false, seats: { me: "x", claude: "y" } }];
  await press("Rematch");
  await press("Start it?");
  expect(posted).toHaveLength(2);
  expect(assign.mock.calls).toEqual([["/n/"]]);
});

test("after a gateway error the next Rematch opens the game that was made", async () => {
  let games: object[] = [];
  const { posted, assign, press } = await rematched(undefined, { post: () => new Response("{}", { status: 503 }), games: () => games });
  games = [{ game_id: "lost", players: ["me", "claude"], is_over: false, seats: { me: "x", claude: "y" } }];
  await press("Rematch");
  await press("Start it?");
  expect(posted).toHaveLength(1);
  expect(assign).toHaveBeenCalledWith(expect.stringContaining("lost"));
});
