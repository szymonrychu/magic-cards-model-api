// A pass refused as stale is sent again only for the board it was pressed on.
import { afterEach, expect, test, vi } from "vitest";
import { createController } from "../game/controller";
import { localRules } from "../game/rules";
import type { BoardSink } from "../game/source";

afterEach(() => vi.unstubAllGlobals());

const tick = () => new Promise((resolve) => setTimeout(resolve));
const board = (step: string) => ({
  you: "me",
  players: [{ username: "me" }, { username: "them" }],
  active_player: "me",
  priority_holder: "me",
  step,
  battlefield: [],
  stack: [],
  hands: { me: [] },
  play_permissions: {},
});

test.each([
  ["upkeep", [3, 4]],
  ["draw", [3]],
])("stale pass, board now at %s", async (now, sent) => {
  const seqs: number[] = [];
  vi.stubGlobal("fetch", async (_url: string, init: RequestInit) => {
    seqs.push((JSON.parse(init.body as string) as { expected_seq: number }).expected_seq);
    return new Response(JSON.stringify(seqs.length === 1 ? { stale: true, allowed: false } : { allowed: true }), { status: seqs.length === 1 ? 409 : 200 });
  });
  let seq = 3;
  let sink!: BoardSink;
  const read = (step: string) => void sink.board(sink.ticket(), board(step) as never);
  const controller = createController({
    gameId: "g",
    uid: "u",
    rules: { ...localRules(null), seq: () => seq },
    source: (s) => {
      sink = s;
      let asked = false;
      return {
        refresh: async () => {
          if (asked) return;
          asked = true;
          seq = 4;
          read(now);
        },
        start() {},
        stop() {},
      };
    },
  });
  read("upkeep");
  void controller.pass();
  await tick();
  await tick();
  expect(seqs).toEqual(sent);
});
