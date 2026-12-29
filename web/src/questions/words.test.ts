import { expect, test } from "vitest";
import { splitWords } from "./words";

const TOP = "top of your library";

test.each([
  // scry
  ["bottom of your library", 0, TOP, 3, "Keep all 3 on top"],
  ["bottom of your library", 1, TOP, 2, "2 on top, 1 to bottom"],
  ["bottom of your library", 3, TOP, 0, "All 3 to bottom"],
  ["your graveyard", 2, TOP, 1, "1 on top, 2 to graveyard"],
  [TOP, 0, "exiled", 4, "Exile all 4"],
  [TOP, 1, "exiled", 3, "1 on top, exile 3"],
  [TOP, 0, "into your graveyard", 4, "All 4 to graveyard"],
  ["your hand", 1, "exile", 2, "1 to hand, exile 2"],
  ["your hand", 2, "the bottom of your library", 3, "2 to hand, 3 to bottom"],
  ["your graveyard", 1, "the top of your library", 2, "2 on top, 1 to graveyard"],
  ["the battlefield", 1, "your graveyard", 4, "1 onto the battlefield, 4 to graveyard"],
  ["your hand", 1, "your library", 4, "1 to hand, 4 to library"],
  ["exiled face down", 1, "graveyard", 3, "Exile 1 face down, 3 to graveyard"],
  ["revealed", 0, "bottom of your library", 5, "All 5 to bottom"],
  ["not moved", 0, "top of the library, in any order", 3, "Keep all 3 on top"],
])("%s %d, %s %d", (movedLabel, moved, keptLabel, kept, words) => {
  expect(splitWords(movedLabel, moved, keptLabel, kept)).toBe(words);
});
