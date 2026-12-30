import { describe, expect, it } from "vitest";
import { fitName, knownName, printsName } from "./describe";
import type { CardView } from "./types";

const measure = (text: string) => text.length;

describe("a name on its strip", () => {
  it("is left to the picture of a whole card only when that says the card's real name", () => {
    const card = (name: string, card_name: string, extra: Partial<CardView> = {}) => ({ name, card_name, face_up: true, ...extra }) as CardView;
    expect(printsName(card("Insectile Aberration", "Delver of Secrets // Insectile Aberration"))).toBe(true);
    expect(printsName(card("Grizzly Bears", "Clone"))).toBe(false);
    expect(printsName(card("Clone", "Clone", { status: { is_copy: true } }))).toBe(false);
    expect(printsName(card("", "Grizzly Bears", { face_up: false }))).toBe(false);
  });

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

describe("a name on a known card", () => {
  const names = ["Elder Gargaroth", "Jace, the Mind Sculptor", "Boseiju, Who Endures", "Thoughtseize", "Primeval Titan", "Urza's Power Plant", "Emrakul, the Promised End"];

  it.each([4, 6, 7, 9, 12, 30])("has no line wider than %i letters", (room) => {
    for (const name of names) {
      for (const most of [1, 2] as const) {
        const lines = knownName(name, room, most, measure);
        expect(lines.length).toBeLessThanOrEqual(most);
        for (const line of lines) expect(line.length, `${name}: ${lines.join("|")}`).toBeLessThanOrEqual(room);
      }
    }
  });

  it("breaks a word before it ends in dots", () => {
    expect(knownName("Thoughtseize", 9, 2, measure)).toEqual(["Thoughts-", "eize"]);
    expect(knownName("Elder Gargaroth", 8, 2, measure)).toEqual(["Elder", "Garga..."]);
  });
});
