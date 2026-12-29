import { expect, test } from "vitest";
import { deckNamer, matchRows, rate, type PastGame } from "./model";

const game = (id: string, outcome: PastGame["outcome"], match: string | null = null, number: number | null = null) =>
  ({ game_id: id, outcome, match_id: match, game_number: number }) as PastGame;

test("groups the games of a match and scores it, abandoned games not counted", () => {
  const rows = matchRows(
    [game("d", "abandoned"), game("c", "won", "m", 3), game("b", "lost", "m", 2), game("a", "won", "m", 1)],
    false,
  );
  expect(rows.map((r) => [r.key, r.result, r.score, r.games.map((g) => g.game_id).join("")])).toEqual([
    ["d", "Abandoned", "", "d"],
    ["m", "Won", "2-1", "abc"],
  ]);
});

test("holds a match back until its first game is loaded", () => {
  const page = [game("x", "won"), game("c", "won", "m", 3), game("b", "lost", "m", 2)];
  expect(matchRows(page, true).map((r) => r.key)).toEqual(["x"]);
  expect(matchRows(page, false).map((r) => r.key)).toEqual(["x", "m"]);
  expect(matchRows(page, true, true).map((r) => r.key)).toEqual(["x", "c", "b"]);
});

test("shows no percentage under five games", () => {
  expect(rate({ games: 4, wins: 4 })).toBeNull();
  expect(rate({ games: 5, wins: 2 })).toBe(40);
});

test("tells two lists with one name apart", () => {
  const name = deckNamer([
    { deck: "aaaa11", name: "Boros" },
    { deck: "bbbb22", name: "Boros" },
    { deck: "cccc33", name: null },
  ]);
  expect(name("aaaa11")).toBe("Boros (aaaa)");
  expect(name("cccc33")).toBe("Own list cccc33");
});

test("a match takes its result and score from the server, and a running one is never won", () => {
  const of = (status: "running" | "finished" | "abandoned", wins: number) =>
    ({ ...game("a", "won", "m", 1), match: { best_of: 3, status, wins, losses: 0 } }) as PastGame;
  expect(matchRows([of("running", 1)], false)[0]).toMatchObject({ result: "Running", score: "1-0" });
  expect(matchRows([of("abandoned", 1)], false)[0].result).toBe("Abandoned");
  expect(matchRows([of("finished", 2)], false)[0]).toMatchObject({ result: "Won", score: "2-0" });
});
