import { expect, test } from "vitest";
import type { Board } from "../api/types";
import { combat } from "./combat";

test("a creature with haste can attack on the turn it arrives", () => {
  const creature = (id: string, keywords: string[]) => ({ id, controller: "me", type_line: "Creature", tapped: false, summoning_sick: true, keywords });
  const board = { you: "me", players: [{ username: "me" }, { username: "them" }], battlefield: [creature("swift", ["haste", "prowess"]), creature("bear", [])] };
  expect(combat.attackCandidates(board as unknown as Board).map((c) => c.id)).toEqual(["swift"]);
});
