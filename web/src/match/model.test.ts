import { describe, expect, it } from "vitest";
import type { MatchView } from "../api/schema.gen";
import { parseDeck } from "../lobby/model";
import { changeLine, deckText, illegal, keepDraft, loadBoards, mainChanges, move, sameBoards, startNext } from "./model";

const LIST = "59 Mountain\n1 Lightning Bolt\n\nSideboard\n2 Forest";

function memory(): Storage {
  const kept = new Map<string, string>();
  return { getItem: (k: string) => kept.get(k) ?? null, setItem: (k: string, v: string) => void kept.set(k, v) } as Storage;
}

describe("boards between two games", () => {
  it("moves one copy and names why a short main deck can not start", () => {
    const start = parseDeck(LIST);
    const out = move(start, "Lightning Bolt", "main");
    expect(illegal(start)).toBe("");
    expect(illegal(out)).toContain("59");
    const swapped = move(out, "Forest", "side");
    expect(illegal(swapped)).toBe("");
    expect(parseDeck(deckText(swapped))).toEqual(swapped);
    expect(sameBoards(start, swapped)).toBe(false);
    expect(changeLine(mainChanges(start, swapped))).toBe("In: 1 Forest. Out: 1 Lightning Bolt.");
  });

  it("keeps an unfinished sideboarding of this game only, and only of the same cards", () => {
    const storage = memory();
    const unfinished = move(parseDeck(LIST), "Mountain", "main");
    keepDraft(storage, "m", 2, deckText(unfinished));
    expect(loadBoards(storage, "m", 2, LIST)).toEqual(unfinished);
    expect(loadBoards(storage, "m", 3, LIST)).toEqual(parseDeck(LIST));
    expect(loadBoards(storage, "m", 2, "60 Island")).toEqual(parseDeck("60 Island"));
  });
});

it("enters the game when the answer to Start was lost", async () => {
  const playing = { status: "playing" } as MatchView;
  const started = await startNext(
    { put: async () => null, next: async () => Promise.reject(new TypeError("Failed to fetch")), read: async () => playing },
    false,
  );
  expect(started).toEqual({ game: playing });
});
