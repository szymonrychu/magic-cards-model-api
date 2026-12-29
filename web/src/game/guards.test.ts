// What a second click, a key pressed too early and a lost answer may not do.
import { afterEach, expect, test, vi } from "vitest";
import { createController } from "./controller";
import { localRules } from "./rules";
import type { BoardSink } from "./source";

const tick = () => new Promise((resolve) => setTimeout(resolve));
afterEach(() => vi.unstubAllGlobals());

const board = (extra: object = {}) => ({
  you: "me",
  players: [{ username: "me" }, { username: "them" }],
  active_player: "me",
  priority_holder: "me",
  step: "precombat_main",
  battlefield: [],
  stack: [],
  exile: [],
  command: [],
  hands: { me: [] },
  graveyards: {},
  play_permissions: {},
  combat: {},
  ...extra,
});

function game(first: object, answer: (url: string) => object = () => ({ allowed: true }), finger = false) {
  const posts: { path: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    if (init.method === "POST") posts.push({ path: url.split("/g/")[1].split("?")[0], body: JSON.parse(init.body as string) });
    return new Response(JSON.stringify(answer(url)));
  });
  let sink!: BoardSink;
  const controller = createController({
    gameId: "g",
    uid: "u",
    finger: () => finger,
    rules: localRules(null),
    source: (s) => {
      sink = s;
      return { refresh: async () => {}, start() {}, stop() {} };
    },
  });
  sink.board(sink.ticket(), first as never);
  const settle = async () => {
    for (let i = 0; i < 5; i++) await tick();
  };
  const sent = () => posts.filter((p) => !p.body.dry_run && p.path !== "decide-forced");
  return { controller, sink, sent, settle };
}

test("a double click casts once and cancels nothing", async () => {
  const bear = { id: "bear", name: "Bear", type_line: "Creature", zone: "hand", cast: {} };
  const g = game(board({ hands: { me: [bear] } }));
  void g.controller.tapCard("bear", { direct: true });
  void g.controller.tapCard("bear", { direct: true });
  await g.settle();
  expect(g.sent().map((p) => p.path)).toEqual(["actions/cast"]);
});

test("'one or both' waits for Cast while a second mode can be chosen", async () => {
  const modes = { minimum: 1, maximum: 2, options: [{ number: 1 }, { number: 2 }] };
  const card = { id: "c", name: "Command", type_line: "Instant", zone: "hand", cast: { modes } };
  const g = game(board({ hands: { me: [card] } }), (url) =>
    url.includes("affordances") ? { targets_anything: false, understood: true, requirements: [], candidates: [] } : { allowed: true },
  );
  void g.controller.tapCard("c", { direct: true });
  void g.controller.cast.toggleMode(1);
  await g.settle();
  expect(g.sent()).toHaveLength(0);
});

test("no key passes while our own action is under way, and a pass names the board it was pressed on", async () => {
  const g = game(board());
  g.sink.log(g.sink.ticket(), 0, { log: [], last_seq: 7 });
  g.sink.board(g.sink.ticket(), board() as never);
  void g.controller.pressMain();
  void g.controller.pressMain();
  await g.settle();
  expect(g.sent()).toEqual([{ path: "actions/pass-priority", body: { player: "me", expected_seq: 7 } }]);
});

test("one tap of a finger does not sacrifice a fetch land", async () => {
  const ability = { index: 0, is_mana_ability: false, cost: "{T}, Pay 1 life, Sacrifice Strand", targeting: {} };
  const land = { id: "f", name: "Strand", type_line: "Land", controller: "me", zone: "battlefield", abilities: [ability] };
  const g = game(board({ battlefield: [land] }), () => ({ allowed: true, actions: [] }), true);
  void g.controller.tapCard("f", { direct: true });
  await g.settle();
  expect(g.sent()).toHaveLength(0);
  expect(g.controller.getState().menu?.items).toHaveLength(1);
});
