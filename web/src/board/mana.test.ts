import { expect, test } from "vitest";
import { manaChips } from "./mana";

test("limited mana is split off the free part, one chip per limit", () => {
  const chips = manaChips({
    floating: { C: 4, U: 1 },
    restricted: [
      { restriction: { text: "Eldrazi only.", understood: true }, amounts: { C: 2 } },
      { restriction: { text: "Gibberish.", understood: false }, amounts: { C: 1, U: 1 } },
    ],
  });
  expect(chips.map((c) => [c.colour, c.amount, c.limit?.understood])).toEqual([
    ["C", 1, undefined],
    ["C", 2, true],
    ["C", 1, false],
    ["U", 1, false],
  ]);
  expect(chips[2].limit!.sentence).toBe('Cannot be used, this limit could not be read: "Gibberish."');
});
