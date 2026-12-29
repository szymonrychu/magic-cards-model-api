import { describe, expect, it } from "vitest";
import { fitName } from "./describe";

const measure = (text: string) => text.length;

describe("a name on its strip", () => {
  it("is whole on one line, else on two at a word border", () => {
    expect(fitName("Mind Stone", 10, 2, measure)).toEqual(["Mind Stone"]);
    expect(fitName("Devourer of Destiny", 11, 2, measure)).toEqual(["Devourer of", "Destiny"]);
    expect(fitName("Thought-Knot Seer", 9, 2, measure)).toEqual(["Thought-", "Knot Seer"]);
  });

  it("drops what follows a comma only when it does not fit", () => {
    expect(fitName("Ugin, Eye of the Storms", 12, 2, measure)).toEqual(["Ugin, Eye of", "the Storms"]);
    expect(fitName("Ugin, Eye of the Storms", 8, 2, measure)).toEqual(["Ugin"]);
  });

  it("leaves what is too long to be cut at the end of a line", () => {
    expect(fitName("Ugin's Labyrinth", 7, 1, measure)).toEqual(["Ugin's Labyrinth"]);
    expect(fitName("Emrakul the Aeons Torn", 11, 2, measure)).toEqual(["Emrakul the", "Aeons Torn"]);
    expect(fitName("Thought-Knot Seer of the Void", 8, 2, measure)).toEqual(["Thought-", "Knot Seer of the Void"]);
  });
});
