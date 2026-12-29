import { expect, test } from "vitest";
import type { Board } from "../api/types";
import { resultOf } from "./result";

const player = (username: string, life: number) => ({ username, life, library_count: 30, counters: {} });
const over = (winner: string, conceded: string[], life: number) =>
  ({ you: "you", winner, drawn: false, conceded, players: [player("you", 12), player("them", life)] }) as unknown as Board;

test("the reason a game ended", () => {
  expect(resultOf(over("you", [], 0))).toEqual({ title: "You win", reason: "them has no life left." });
  expect(resultOf(over("them", ["you"], 7))).toEqual({ title: "You lose", reason: "You conceded." });
});
