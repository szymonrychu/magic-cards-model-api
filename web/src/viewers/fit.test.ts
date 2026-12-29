import { expect, test } from "vitest";
import { fit } from "./fit";

const rules = { min: 90, max: 120, ratio: 1.4, gap: 0 };

test.each([
  // cards per lane, rooms, then: card width, columns, scrolls
  ["one row when the width holds it", [4], [{ w: 600, h: 200 }], 120, [4], false],
  ["an empty lane takes one card, the other the rest", [4, 0], [{ w: 600, h: 200 }], 120, [4, 1], false],
  ["the window grows before the cards shrink", [8], [{ w: 480, h: 200 }, { w: 480, h: 400 }], 120, [4], false],
  ["then they shrink", [8], [{ w: 480, h: 300 }], 106, [4], false],
  ["and only then it scrolls", [60], [{ w: 450, h: 300 }], 90, [5], true],
] as const)("%s", (_, counts, boxes, width, columns, scrolls) => {
  const found = fit(counts.map((count) => ({ count })), [...boxes], rules);
  expect([found.width, found.columns, found.scrolls]).toEqual([width, columns, scrolls]);
});
