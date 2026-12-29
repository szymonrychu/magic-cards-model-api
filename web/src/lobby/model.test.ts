import { expect, test, vi } from "vitest";
import { startGame, type Http } from "./api";
import { deckList, loadPicks, parseDeck, presentPick, problemText, recordText, records, stacks } from "./model";

function storage(items: Record<string, string> = {}): Storage {
  return {
    getItem: (k) => items[k] ?? null,
    setItem: (k, v) => void (items[k] = v),
    removeItem: (k) => void delete items[k],
  } as Storage;
}

test("a decklist is read like the server reads it and stacked by mana value", () => {
  const { main, side } = parseDeck("# Deck\n2 Bolt\n2x Bolt [2X2] 117\n4 Mountain\n\n1 Duress\nSB: 2 Negate\n");
  expect(main).toEqual([
    { name: "Bolt", count: 4 },
    { name: "Mountain", count: 4 },
  ]);
  expect(side).toEqual([
    { name: "Duress", count: 1 },
    { name: "Negate", count: 2 },
  ]);
  const facts = {
    Bolt: { type_line: "Instant", cmc: 1, image: null },
    Mountain: { type_line: "Basic Land - Mountain", cmc: 0, image: null },
  };
  const { columns, curve } = stacks(main, facts);
  expect(columns.map((c) => c.title)).toEqual(["MV 1", "Lands"]);
  expect(curve).toEqual([0, 4, 0, 0, 0, 0]);
});

test("the old lobby's picks and pasted list carry over", () => {
  const old = storage({ "mcm.decks.v1": '{"#ai-bundled":"tron.txt"}', "mcm.ownDeck.v1": "4 Bolt" });
  expect(loadPicks(old)).toEqual({ me: "pasted", opp: "bundled:tron.txt" });
});

test("start sends both decks, the AI at Sonnet high, keeps both seats and asks for the AI", async () => {
  const request = vi.fn(async (_method: string, path: string) =>
    path.endsWith("/games") ? { game_id: "abc", seat_uids: { you: "u1", claude: "u2" } } : {},
  );
  const kept = storage();
  const id = await startGame(
    kept,
    {
      me: { name: "you", deckId: "d1" },
      opp: { name: "claude", text: "4 Bolt" },
      buddy: true,
      seed: "7",
      pairs: [
        { model: "claude-opus-5", effort: "high" },
        { model: "claude-sonnet-5", effort: "high" },
      ],
    },
    request as unknown as Http,
  );
  expect(id).toBe("abc");
  expect(request.mock.calls[0]).toEqual([
    "POST",
    "/api/lobby/games",
    {
      players: [
        { username: "you", ai: false, deck_id: "d1", buddy: true },
        { username: "claude", ai: true, decklist_text: "4 Bolt", model: "claude-sonnet-5", effort: "high" },
      ],
      seed: 7,
    },
  ]);
  expect(request.mock.calls[1]).toEqual(["POST", "/api/lobby/games/abc/ai-seat/start", { uid: "u2" }]);
  expect(JSON.parse(kept.getItem("mcm.games.v1")!)).toEqual([{ gameId: "abc", uid: "u1", aiUid: "u2" }]);
});

test("a deck's record stays silent under five games", () => {
  const won = records([
    { deck: "a", games: 5, wins: 3 },
    { deck: "b", games: 4, wins: 4 },
  ]);
  expect(recordText(won.a, true)).toBe("Won 3 of 5 games (60%)");
  expect(recordText(won.b)).toBe("not enough games");
});

test("a problem shows no internals and keeps the line readable", () => {
  expect(problemText({ card: "Nope", message: "Scryfall has no card matching {'fuzzy': 'Nope'}: none" })).toBe(
    "No card is named Nope.",
  );
  expect(problemText({ message: "unrecognised decklist line: 'four Bolt'" })).toBe('This line can not be read: "four Bolt".');
});

test("each side keeps its own pasted list", () => {
  const listed = deckList([], [], { me: "60 Mountain", opp: "60 Forest" });
  expect(listed.map((d) => d.ref)).toEqual(["pasted", "pasted:opp"]);
});

test("an own deck not there yet is not replaced by another", () => {
  const decks = deckList([{ file: "boros_energy.txt", name: "Boros", fingerprint: "f" } as never], [], { me: "", opp: "" });
  expect(presentPick(decks, "own:mine", "me", true)).toBeUndefined();
  expect(presentPick(decks, "bundled:gone.txt", "me", true)?.name).toBe("Boros");
});
