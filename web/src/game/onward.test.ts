import { expect, test } from "vitest";
import type { Board } from "../api/types";
import { onward } from "./onward";

const creature = { controller: "me", type_line: "Creature - Bear", tapped: false, summoning_sick: false };
const defaults = { precombat_main: "mine", declare_attackers: "both", postcombat_main: "mine", end_step: "theirs" };
const board = (extra: object) => ({ you: "me", active_player: "me", step: "upkeep", turns_taken: 3, battlefield: [], combat: { attacks: [] }, ...extra }) as unknown as Board;

test.each<[string, object, Record<string, string>, string]>([
  ["my turn", {}, defaults, "To main 1"],
  ["after main 1", { step: "precombat_main" }, defaults, "To attack"],
  ["nothing left in my turn", { step: "postcombat_main" }, defaults, "End turn"],
  ["their turn", { active_player: "them" }, defaults, "To attack"],
  ["their end step", { active_player: "them", step: "end_step" }, defaults, "To my main 1"],
  ["nothing ticked", { step: "draw" }, {}, "End turn"],
  ["nothing ticked, their turn", { active_player: "them" }, {}, "Next turn"],
  ["nothing ticked, my creature can attack", { step: "precombat_main", battlefield: [creature] }, {}, "To attack"],
  ["nothing of mine ticked, my creature can attack", { active_player: "them", battlefield: [creature] }, {}, "Next turn"],
  ["no attackers, no blocks", { active_player: "them" }, { declare_blockers: "theirs", end_step: "theirs" }, "To end step"],
  ["an attack on me", { active_player: "them", step: "declare_attackers", combat: { attacks: [{ defender: "me" }] } }, defaults, "To blocks"],
])("%s", (_, extra, stops, label) => {
  expect(onward(board(extra), { stops, askAttackers: true, once: [] })).toBe(label);
});

test("with idle stops skipped the label names no step the run may pass", () => {
  const settings = { stops: defaults, askAttackers: true, once: [], skipIdle: true };
  expect(onward(board({}), settings)).toBe("Next stop");
  expect(onward(board({ step: "postcombat_main" }), settings)).toBe("End turn");
  // the first stop of our next turn is kept
  expect(onward(board({ active_player: "them", step: "end_step" }), settings)).toBe("To my main 1");
});
