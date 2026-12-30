import { expect, test, vi } from "vitest";
import { startGame, type Http } from "./api";
import { chosenPair, deckList, listedPair, opponentName, loadPicks, parseDeck, presentPick, rematchPick, problemText, recordText, records, stacks } from "./model";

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

test("start sends both decks, the chosen AI, keeps both seats and asks for the AI", async () => {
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
      pair: { model: "opus", effort: "medium" },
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
        { username: "claude", ai: true, decklist_text: "4 Bolt", model: "opus", effort: "medium" },
      ],
      seed: 7,
    },
  ]);
  expect(request.mock.calls[1]).toEqual(["POST", "/api/lobby/games/abc/ai-seat/start", { uid: "u2" }]);
  expect(JSON.parse(kept.getItem("mcm.games.v1")!)).toEqual([{ gameId: "abc", uid: "u1", aiUid: "u2" }]);
});

test("a best of three starts as a match, and its AI seat is found on the games list", async () => {
  const request = vi.fn(async (method: string, path: string) => {
    if (path.endsWith("/matches")) return { match_id: "m1", game_id: "abc", seat_uid: "u1" };
    if (method === "GET") return { games: [{ game_id: "abc", seats: { you: "u1", claude: "u2" }, agents: { claude: {} } }] };
    return {};
  });
  const kept = storage();
  const seat = (name: string) => ({ name, text: "4 Bolt" });
  const start = { me: seat("you"), opp: seat("claude"), buddy: false, bo3: true, seed: "", pair: { model: "sonnet", effort: "low" } };
  expect(await startGame(kept, start, request as unknown as Http)).toBe("abc");
  expect(request.mock.calls[0]).toMatchObject(["POST", "/api/matches", { players: [{ ai: false }, { ai: true, model: "sonnet", effort: "low" }] }]);
  expect(request.mock.calls.map((call) => call[1])).toEqual(["/api/matches", "/api/lobby/games?uids=u1", "/api/lobby/games/abc/ai-seat/start"]);
  expect(JSON.parse(kept.getItem("mcm.games.v1")!)).toEqual([{ gameId: "abc", uid: "u1", aiUid: "u2" }]);
  expect(JSON.parse(kept.getItem("mcm.matches.v1")!)).toEqual({ abc: "m1" });
});

test("only Sonnet pairs can be pressed or are chosen, at high first", () => {
  const pairs = [
    { model: "claude-opus-5", effort: "high" },
    { model: "claude-sonnet-5", effort: "low" },
    { model: "claude-sonnet-5", effort: "high" },
  ];
  expect(listedPair(pairs, "high")).toBe(pairs[2]);
  expect(listedPair(pairs, "medium")).toBeUndefined();
  expect(chosenPair(pairs)).toBe(pairs[2]);
  expect(chosenPair(pairs, pairs[1])).toBe(pairs[1]);
  expect(chosenPair(pairs, pairs[0])).toBe(pairs[2]);
  expect(chosenPair(pairs.slice(0, 2), pairs[0])).toBe(pairs[1]);
  expect(chosenPair(pairs.slice(0, 1))).toBeUndefined();
  expect([opponentName("claude-sonnet-5", "medium"), opponentName("claude-opus-5", null)]).toEqual(["Thinks a bit", "Opus, Thinks hard"]);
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

test("a rematch picks the kept deck with that list, else the list of the game itself", () => {
  const decks = deckList([{ file: "a.txt", name: "A", fingerprint: "fa" } as never], [], { me: "", opp: "" });
  expect(rematchPick(decks, "fa", "me")).toBe("bundled:a.txt");
  expect(rematchPick(decks, "gone", "opp")).toBe("again:opp");
});
