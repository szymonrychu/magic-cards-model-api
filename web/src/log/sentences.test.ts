import { expect, test } from "vitest";
import { logLines } from "./lines";
import { plain, sentences, type LedgerRow, type Snapshot } from "./sentences";

const board = (patch: Snapshot = {}): Snapshot => ({
  hands: { you: [], practice: [] },
  battlefield: [],
  stack: [],
  combat: [],
  ...patch,
});

/** What the board held before, the row, the board after it, the sentence. */
const cases: [string, Snapshot, Partial<LedgerRow>, Snapshot, string][] = [
  ["keep", board(), { action: "mulligan_declared", detail: { player: "you", take: false } }, board(), "You keep your hand."],
  [
    "land",
    board({ hands: { you: [], practice: ["Arid Mesa", "Plains"] } }),
    { action: "play_land", detail: { player: "practice", card: "id" } },
    board({ hands: { you: [], practice: ["Plains"] } }),
    "Practice plays Arid Mesa.",
  ],
  [
    "cast",
    board({ hands: { you: ["Lightning Bolt"], practice: [] } }),
    { action: "cast", detail: { player: "you" } },
    board({ stack: [{ name: "Lightning Bolt", targets: ["practice"] }] }),
    "You cast Lightning Bolt at Practice.",
  ],
  [
    "attack on a planeswalker",
    board(),
    { action: "attack", detail: { player: "practice", attackers: [1, 2] } },
    board({
      battlefield: ["you: Ajani, Nacatl Avenger (loyalty=3)"],
      combat: ["Ragavan, Nimble Pilferer -> 6a1f2ed7-3caf-4a08-8a85-3df1c9a13d84", "Cat Token -> 6a1f2ed7-3caf-4a08-8a85-3df1c9a13d84"],
    }),
    "Practice attacks Ajani with Ragavan and 1 other.",
  ],
  [
    "block",
    board(),
    { action: "declare_blockers", detail: { player: "you", blocks: [1] } },
    board({
      battlefield: ["you: Ocelot Pride [1/1]", "you: Ajani, Nacatl Pariah"],
      combat: ["Ranger-Captain of Eos -> you (blocked by Ajani, Nacatl Pariah, Ocelot Pride)"],
    }),
    "You block Ranger-Captain of Eos with Ajani and Ocelot Pride.",
  ],
  ["no block", board(), { action: "declare_blockers", detail: { player: "practice", blocks: [] } }, board(), "Practice does not block."],
  [
    "targets",
    board(),
    { action: "decide", detail: { player: "practice", kind: "choose_targets", prompt: "choose targets for Guide of Souls" } },
    board({ stack: [{ name: "Guide of Souls", targets: ["Ocelot Pride"] }] }),
    "Practice chooses Ocelot Pride for Guide of Souls.",
  ],
  [
    "discard",
    board({ hands: { you: ["Plains"], practice: [] } }),
    { action: "decide", detail: { player: "you", kind: "choose_cards", prompt: "discard 1 card(s)" } },
    board(),
    "You discard Plains.",
  ],
  [
    "resolve",
    board(),
    { action: "pass_priority", detail: { player: "you", resolved: "Guide of Souls's triggered ability" } },
    board(),
    "Guide of Souls's triggered ability resolves.",
  ],
  [
    "a name with 's",
    board(),
    { action: "pass_priority", detail: { player: "you", resolved: "Mishra's Bauble's activated ability" } },
    board(),
    "Mishra's Bauble's activated ability resolves.",
  ],
  [
    "a land from a hidden hand",
    board({ hands: { you: [], practice: ["<hidden>", "<hidden>"] } }),
    { action: "play_land", detail: { player: "practice", card: "id" } },
    board({ hands: { you: [], practice: ["<hidden>"] }, battlefield: ["practice: Mountain"] }),
    "Practice plays Mountain.",
  ],
  [
    "blocks answered as a question",
    board(),
    { action: "decide", detail: { player: "you", kind: "declare_blockers", prompt: "declare blockers", pairs: [{}] } },
    board({ combat: ["Grizzly Bears -> you (blocked by Llanowar Elves)"] }),
    "You block Grizzly Bears with Llanowar Elves.",
  ],
  ["no attack answered", board(), { action: "decide", detail: { player: "you", kind: "declare_attackers", pairs: [] } }, board(), "You do not attack."],
  [
    "a yes without rule numbers",
    board(),
    { action: "decide", detail: { player: "you", kind: "may", accept: true, prompt: "draw a card (CR 603.5)?" } },
    board(),
    "You say yes: draw a card.",
  ],
  ["pass", board(), { action: "pass_priority", detail: { player: "practice" } }, board(), "Practice passes."],
  ["game over", board(), { action: "game_over", detail: { winner: "practice" } }, board(), "Practice wins the game."],
];

test.each(cases)("%s", (_, before, row, after, sentence) => {
  const rows = [
    { seq: 1, action: "create_game", snapshot: before },
    { seq: 2, snapshot: after, ...row } as LedgerRow,
  ];
  expect(plain(sentences(rows, "you").get(2)!.parts)).toBe(sentence);
});

test("another seat's discard is told by its graveyard, and its refused tries not at all", () => {
  const rows = [
    { seq: 1, action: "create_game", snapshot: board({ hands: { you: [], practice: ["<hidden>", "<hidden>"] }, graveyards: { practice: [] } }) },
    {
      seq: 2,
      action: "decide",
      detail: { player: "practice", kind: "choose_cards", prompt: "", card_ids: ["a", "b"] },
      snapshot: board({ graveyards: { practice: ["Plains", "Opt"] } }),
    },
    { seq: 3, action: "cast", detail: { player: "practice", allowed: false, reason: "" } },
  ];
  expect(plain(sentences(rows, "you").get(2)!.parts)).toBe("Practice discards Plains and Opt.");
  // the live log leaves the refused try out, the replay keeps its sentence
  expect(logLines(rows as never, "you").map((line) => line.seq)).toEqual([1, 2]);
  expect(plain(sentences(rows, "you").get(3)!.parts)).toBe("Practice tries to cast a spell.");
});
