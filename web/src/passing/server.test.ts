// The server keeps passing settings by game; the player's own follow them.
import { afterEach, expect, test, vi } from "vitest";
import { createController } from "../game/controller";
import type { BoardSink } from "../game/source";
import { createServerPassing } from "./server";
import { createSettings } from "./settings";

afterEach(() => vi.unstubAllGlobals());

test("sends the player's settings once to a game that holds others", async () => {
  const own = { stops: { upkeep: "both" }, keep_priority: false };
  const storage = new Map([["mcm.settings.v1", JSON.stringify({ passing: own })]]);
  const sent: unknown[] = [];
  const view = { active: true, settings: { stops: {}, keep_priority: true }, run: null, one_time_stops: [] };
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    // no login
    if (url.includes("/me/")) return new Response("{}", { status: 404 });
    if (init.method === "PUT") sent.push(JSON.parse(init.body as string));
    return new Response(JSON.stringify(view));
  });
  const settings = createSettings("g", { getItem: (k) => storage.get(k) ?? null, setItem: (k, v) => void storage.set(k, v) } as Storage);
  const passing = createServerPassing("g", "u", settings);
  await passing.read!();
  await passing.read!();
  expect(sent).toEqual([own]);
});

const storageOf = (values: [string, string][] = []) => {
  const map = new Map(values);
  return { getItem: (k: string) => map.get(k) ?? null, setItem: (k: string, v: string) => void map.set(k, v) } as Storage;
};
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const soon = () => new Promise((resolve) => setTimeout(resolve, 5));
const viewOf = (settings: object) => ({ active: true, settings: { stops: {}, yields: [], auto_answers: [], keep_priority: false, ...settings }, run: null, one_time_stops: [], seq: 1 });

/** A controller on a board with one sorcery in hand; `sent` is what it posted or put. */
async function casting(refusePut: boolean) {
  const sent: string[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    if (url.includes("/me/")) return reply({}, 404);
    if (init.method !== "GET") sent.push(`${init.method} ${url.split("/games/g/")[1].split("?")[0]} ${init.body}`);
    if (url.includes("/passing")) return init.method === "PUT" && refusePut ? reply({ detail: "boom" }, 502) : reply(viewOf({}));
    return reply({ allowed: true, actions: [] });
  });
  const passing = createServerPassing("g", "u", createSettings("g", storageOf()));
  await passing.read!();
  sent.length = 0;
  let sink!: BoardSink;
  const controller = createController({
    gameId: "g",
    uid: "u",
    rules: passing,
    heldKeep: () => true,
    source: (s) => {
      sink = s;
      return { refresh: async () => {}, start() {}, stop() {} };
    },
  });
  const hand = [{ id: "c1", name: "Ponder", types: ["sorcery"], card_types: ["Sorcery"], zone: "hand" }];
  const board = { you: "me", players: [{ username: "me" }, { username: "them" }], active_player: "me", priority_holder: "me", step: "precombat_main", battlefield: [], exile: [], stack: [], hands: { me: hand }, play_permissions: {} };
  void sink.board(sink.ticket(), board as never);
  await soon();
  return { controller, passing, sent };
}

test("no run starts while a cast is being made", async () => {
  const { controller, passing, sent } = await casting(false);
  controller.getState().action = { kind: "cast", cardId: "c1", card: { id: "c1", name: "Ponder" }, slots: [], modes: [] } as never;
  await controller.passing.passUntil("end_of_turn");
  await controller.passing.passThisTurn();
  await passing.passUntilStep("end_step");
  expect(sent).toEqual([]);
  expect(controller.getState().notices.map((n) => n.text)).toContain("Finish or cancel the cast first.");
});

test("a cast is not sent when keep priority could not be set", async () => {
  const { controller, sent } = await casting(true);
  await controller.tapCard("c1", { direct: true });
  await soon();
  expect(sent.filter((line) => !line.includes("dry_run"))).toEqual(['PUT passing {"keep_next":true}']);
  expect(controller.getState().notices).toHaveLength(1);
});

test("quick stop changes are written one after another and all stay", async () => {
  let game: { stops: object } = { stops: {} };
  const held: (() => void)[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    if (url.includes("/me/")) return reply({}, 404);
    if (init.method === "PUT") {
      game = { ...game, ...JSON.parse(init.body as string) };
      const answer = viewOf(game);
      await new Promise<void>((resolve) => held.push(resolve));
      return reply(answer);
    }
    return reply(viewOf(game));
  });
  const passing = createServerPassing("g", "u", createSettings("g", storageOf()));
  await passing.read!();
  void passing.setSide("upkeep", "mine");
  void passing.setSide("draw", "mine");
  await soon();
  expect(held).toHaveLength(1);
  held[0]();
  await soon();
  expect(passing.side("draw")).toBe("mine");
  void passing.setSide("end_step", "mine");
  await soon();
  held[1]();
  await soon();
  held[2]();
  await soon();
  expect(game.stops).toEqual({ upkeep: "mine", draw: "mine", end_step: "mine" });
});

test("a change in an old tab keeps what another tab saved", async () => {
  let stored: { passing?: object; ui?: object } = { passing: { stops: {}, keep_priority: true } };
  vi.stubGlobal("fetch", async (_url: string, init: RequestInit) => {
    if (init.method === "PUT") stored = JSON.parse(init.body as string).preferences;
    return reply({ preferences: stored });
  });
  const old = createSettings("g", storageOf());
  const other = createSettings("g", storageOf());
  await old.loaded;
  await other.loaded;
  other.setPassing({ keep_priority: false }, {});
  await soon();
  old.setAccount({ playmat: "ocean" });
  old.setPassing({ on_stack: false }, {});
  await soon();
  expect(stored).toEqual({ passing: { stops: {}, keep_priority: false, on_stack: false }, ui: { playmat: "ocean" } });
});

test("preferences that could not be read put nothing into the game", async () => {
  const puts: unknown[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    if (url.includes("/me/")) return reply({}, 502);
    if (init.method === "PUT") puts.push(JSON.parse(init.body as string));
    return reply(viewOf({}));
  });
  const local = JSON.stringify({ passing: { keep_priority: true } });
  const passing = createServerPassing("g", "u", createSettings("g", storageOf([["mcm.settings.v1", local]])));
  await passing.read!();
  expect(puts).toEqual([]);
});

test("Stop does not wait behind a setting that hangs", async () => {
  const sent: string[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    if (url.includes("/me/")) return reply({}, 404);
    sent.push(init.method!);
    if (init.method === "PUT") await new Promise(() => {});
    return reply(viewOf({}));
  });
  const passing = createServerPassing("g", "u", createSettings("g", storageOf()));
  await passing.read!();
  sent.length = 0;
  void passing.setSide("upkeep", "mine");
  await soon();
  void passing.stop();
  await soon();
  expect(sent).toEqual(["PUT", "DELETE"]);
});

test("a tap on a step's icon says what is now set", async () => {
  vi.stubGlobal("fetch", async (url: string) => (url.includes("/me/") ? reply({}, 404) : reply(viewOf({}))));
  const passing = createServerPassing("g", "u", createSettings("g", storageOf()));
  await passing.read!();
  const said: string[] = [];
  passing.attach!({ held: () => null, say: (text) => said.push(text), shown: () => ({ seq: 1, unchanged: async () => true }) });
  await passing.cycle("upkeep");
  expect(said).toEqual(["Stop at upkeep: your turn"]);
});

test("the main button runs to the next stop on the board shown, a resolve stays one pass", async () => {
  const { controller, sent } = await casting(false);
  void controller.pressMain();
  // the second tap of a double tap
  void controller.pressMain();
  await soon();
  expect(sent).toEqual([expect.stringMatching(/^POST passing\/run \{"until":"something","expected_seq":1\}$/)]);
  sent.length = 0;
  await new Promise((resolve) => setTimeout(resolve, 450));
  controller.getState().board!.stack.push({ id: "s", name: "Shock", controller: "them" } as never);
  void controller.pressMain();
  await soon();
  expect(sent).toEqual([expect.stringMatching(/^POST actions\/pass-priority/)]);
});
