// Late answers in the cast strip: what was asked for one cast must not land on
// another, or on none.
import { afterEach, expect, test, vi } from "vitest";
import { createController } from "./controller";
import { localRules } from "./rules";

function server() {
  const calls: { path: string; answer(json: unknown): void }[] = [];
  vi.stubGlobal("fetch", (url: string) => {
    return new Promise((resolve) => calls.push({ path: url, answer: (json) => resolve(new Response(JSON.stringify(json))) }));
  });
  return calls;
}

afterEach(() => vi.unstubAllGlobals());

const tick = () => new Promise((resolve) => setTimeout(resolve));
const spell = (id: string) => ({ id, name: id, type_line: "Instant", zone: "hand", cast: { targeting: { targets_anything: true } } });
const affordance = {
  targets_anything: true,
  understood: true,
  requirements: [{ phrase: "any target", count: 1, minimum: 1 }],
  candidates: [{ id: "them", kind: "player", name: "them", requirements: [0] }],
};

test("an affordance that answers late lands neither on a cancelled cast nor on the next card", async () => {
  const calls = server();
  const controller = createController({
    gameId: "g",
    uid: "u",
    rules: localRules(null),
    source: (sink) => {
      sink.board(sink.ticket(), {
        you: "me",
        players: [{ username: "me" }, { username: "them" }],
        battlefield: [],
        hands: { me: [spell("bolt"), spell("strike")] },
        play_permissions: {},
      } as never);
      return { refresh: async () => {}, start() {}, stop() {} };
    },
  });
  const asked = (card: string) => calls.find((c) => c.path.includes(`affordances/${card}`))!;

  void controller.tapCard("bolt", { direct: true });
  controller.cancel();
  asked("bolt").answer(affordance);
  await tick();
  expect(controller.getState().action).toBeNull();

  void controller.tapCard("strike", { direct: true });
  controller.cancel();
  void controller.tapCard("bolt", { direct: true });
  asked("strike").answer(affordance);
  await tick();
  expect(controller.getState().action).toMatchObject({ cardId: "bolt", affordance: null, slots: [] });
});

test("a tapped source takes its own tap back, and a cast paused on a question is cancelled", async () => {
  const calls = server();
  const land = { id: "m", name: "Mountain", controller: "me", tapped: true, zone: "battlefield", type_line: "Land" };
  const board = (undo: object, pending_decision: object | null = null) => ({
    you: "me",
    players: [{ username: "me" }, { username: "them" }],
    battlefield: [land],
    hands: { me: [] },
    play_permissions: {},
    pending_decision,
    undo: { me: { player: "me", ...undo } },
  });
  let read!: (next: object) => void;
  const controller = createController({
    gameId: "g",
    uid: "u",
    rules: localRules(null),
    source: (sink) => {
      read = (next) => void sink.board(sink.ticket(), next as never);
      return { refresh: async () => {}, start() {}, stop() {} };
    },
  });

  read(board({ permanents: ["m"], cancel: false }));
  void controller.tapCard("m", { direct: true });
  expect(calls.at(-1)!.path).toContain("actions/undo");

  read(board({ permanents: [], cancel: true }, { kind: "may", player: "me", prompt: "?", generation: 1 }));
  void controller.escape();
  expect(calls.at(-1)!.path).toContain("actions/cancel-cast");
});
