import { expect, test } from "vitest";
import { keyMoments, turnMarks } from "./moments";

const step = (turn: number, actor: string) => ({ actor, entry: { turn } });
const steps = [step(1, "a"), step(1, "b"), step(2, "b"), step(2, "a"), step(3, "a")];

test("turns begin at their first step", () => {
  expect(turnMarks(steps)).toEqual([
    { step: 0, turn: 1 },
    { step: 2, turn: 2 },
    { step: 4, turn: 3 },
  ]);
});

test("a turning point lands on that player's first step of the turn", () => {
  const review = {
    action: "ai_review",
    detail: { turning_points: { a: [{ turn: 2, action: "held back", why: "w" }], b: [{ turn: 3 }, { turn: 9 }] } },
  };
  expect(keyMoments([{ action: "advance" }, review], steps).map((m) => [m.player, m.step])).toEqual([
    ["a", 3],
    ["b", 4],
  ]);
});
