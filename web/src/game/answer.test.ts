import { afterEach, expect, test, vi } from "vitest";
import { createController, UNSEEN_MS } from "./controller";
import { localRules } from "./rules";
import type { BoardSink } from "./source";

afterEach(() => vi.unstubAllGlobals());

test("yes answers a question standing above a cast", async () => {
  const posts: string[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    if (init.method === "POST" && !JSON.parse(init.body as string).dry_run) posts.push(url.split("/g/")[1].split("?")[0]);
    return new Response(JSON.stringify({ allowed: true }));
  });
  let sink!: BoardSink;
  const controller = createController({
    gameId: "g",
    uid: "u",
    rules: localRules(null),
    source: (s) => {
      sink = s;
      return { refresh: async () => {}, start() {}, stop() {} };
    },
  });
  const spell = { id: "s", name: "Mode", type_line: "Instant", zone: "hand", cast: { modes: { minimum: 1, maximum: 2, options: [{ number: 1 }, { number: 2 }] } } };
  const board = {
    you: "me",
    players: [{ username: "me" }],
    active_player: "me",
    priority_holder: "me",
    step: "precombat_main",
    battlefield: [],
    stack: [],
    exile: [],
    command: [],
    hands: { me: [spell] },
    graveyards: {},
    play_permissions: {},
    combat: {},
  };
  sink.board(sink.ticket(), board as never);
  await controller.tapCard("s", { direct: true });
  expect(controller.getState().action).not.toBeNull();
  sink.board(sink.ticket(), { ...board, pending_decision: { kind: "may", player: "me", generation: 3, prompt: "Gain 1 life?" } } as never);
  await new Promise((done) => setTimeout(done));
  posts.length = 0;
  // a person reads the question first
  await new Promise((done) => setTimeout(done, UNSEEN_MS));
  void controller.answer(true);
  await new Promise((done) => setTimeout(done));
  expect(posts).toEqual(["decide"]);
});
