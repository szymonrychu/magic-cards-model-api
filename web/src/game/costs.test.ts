// What a cast or an activation gives up, and the number it announces: under
// which fields they reach the server.
import { afterEach, expect, test, vi } from "vitest";
import { createController } from "./controller";
import { alternativesFor } from "./costs";
import { localRules } from "./rules";
import { menus } from "../logic/menus";

const tick = () => new Promise((resolve) => setTimeout(resolve));
afterEach(() => vi.unstubAllGlobals());

const creature = (id: string) => ({ id, name: id, controller: "me", zone: "battlefield", type_line: "Creature" });
const entry = (kind: string, key: string, ids: string[], extra: object = {}) => ({
  kind,
  key,
  description: `${kind} a card`,
  minimum: 1,
  maximum: 1,
  count_is_x: false,
  candidates: ids.map((id) => ({ id, name: id, pays: kind })),
  ...extra,
});

/** A game with `card` in hand (or on the battlefield) that answers every read with `affordance`. */
function game(card: object, affordance: object | ((url: string) => object)) {
  const posts: Record<string, unknown>[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    if (init.method === "POST") {
      posts.push(JSON.parse(init.body as string));
      return new Response(JSON.stringify({ allowed: true }));
    }
    const read = typeof affordance === "function" ? affordance(url) : affordance;
    return new Response(JSON.stringify({ targets_anything: false, understood: true, requirements: [], candidates: [], ...read }));
  });
  const onBoard = (card as { zone?: string }).zone === "battlefield";
  const controller = createController({
    gameId: "g",
    uid: "u",
    rules: localRules(null),
    source: (sink) => {
      sink.board(sink.ticket(), {
        you: "me",
        players: [{ username: "me" }, { username: "them" }],
        active_player: "me",
        priority_holder: "me",
        step: "precombat_main",
        battlefield: [creature("bear"), creature("elf"), ...(onBoard ? [card] : [])],
        stack: [],
        exile: [],
        command: [],
        hands: { me: [creature("spare"), ...(onBoard ? [] : [card])].map((c) => ({ ...c, zone: "hand" })) },
        graveyards: {},
        play_permissions: {},
        combat: {},
      } as never);
      return { refresh: async () => {}, start() {}, stop() {} };
    },
  });
  const sent = () => posts.filter((p) => !p.dry_run);
  const settle = async () => {
    for (let i = 0; i < 5; i++) await tick();
  };
  return { controller, sent, settle };
}

const spell = (oracle_text: string) => ({ id: "s", name: "Spell", type_line: "Sorcery", oracle_text, cast: {} });

test("what is chosen for a cost waits for the main button and goes under the cost's own field", async () => {
  const g = game(spell("As an additional cost to cast this spell, sacrifice a creature or discard a card."), {
    mandatory_costs: [
      entry("sacrifice", "sacrificing", ["bear", "elf"], { choice_group: 0 }),
      entry("discard", "discarding", ["spare"], { choice_group: 0 }),
    ],
  });
  void g.controller.tapCard("s", { direct: true });
  await g.settle();
  expect(g.controller.main()!.disabled).toBe(true);
  void g.controller.tapCard("bear");
  void g.controller.tapCard("spare");
  await g.settle();
  expect(g.sent()).toHaveLength(0);
  void g.controller.pressMain();
  await g.settle();
  expect(g.sent()[0]).toMatchObject({ card_id: "s", discarding: ["spare"] });
  // the other alternative was dropped
  expect(g.sent()[0]).not.toHaveProperty("sacrificing");
});

test("'or pay' is a choice beside the cards and names none", async () => {
  const g = game(spell("As an additional cost to cast this spell, sacrifice a creature or pay {3}."), {
    mandatory_costs: [entry("sacrifice", "sacrificing", ["bear"], { choice_group: 0, or_pay: "pay {3}" })],
  });
  void g.controller.tapCard("s", { direct: true });
  await g.settle();
  expect(g.controller.main()!.disabled).toBe(true);
  void g.controller.cast.payInstead(0);
  void g.controller.pressMain();
  await g.settle();
  expect(g.sent()[0]).not.toHaveProperty("sacrificing");
});

test("a divided X is split by the chosen X", async () => {
  const card = { id: "s", name: "Smash", type_line: "Sorcery", cast: { needs_x: true, targeting: { targets_anything: true } } };
  const g = game(card, {
    targets_anything: true,
    requirements: [{ phrase: "up to two targets", count: 2, minimum: 0 }],
    candidates: [{ id: "bear", name: "bear", requirements: [0] }],
    division: { amount: null, amount_from: "x", doubled_if_x_at_least: 6, what: "damage" },
  });
  void g.controller.tapCard("s", { direct: true });
  await g.settle();
  void g.controller.cast.setX(6);
  await g.settle();
  void g.controller.tapCard("bear");
  await g.settle();
  const { divided } = await import("../play/CastStrip");
  expect(divided(g.controller.getState().action!)).toBe(12);
  void g.controller.cast.setShare("bear", 12);
  void g.controller.pressMain();
  await g.settle();
  expect(g.sent()[0]).toMatchObject({ x_value: 6, targets: ["bear"], shares: [12] });
});

test("-X sends the chosen X", async () => {
  const walker = {
    id: "w",
    name: "Walker",
    controller: "me",
    zone: "battlefield",
    type_line: "Planeswalker",
    counters: { loyalty: 4 },
    abilities: [{ index: 0, cost: null, needs_x: true, loyalty: { amount: null, label: "-X", amount_from: "x" } }],
  };
  const g = game(walker, {});
  void g.controller.tapCard("w", { direct: true });
  await g.settle();
  void g.controller.cast.setX(3);
  await g.settle();
  void g.controller.pressMain();
  await g.settle();
  expect(g.sent()[0]).toMatchObject({ card_id: "w", ability_index: 0, x_value: 3 });
});

const option = (alternative_cost: string) => ({ keyword: alternative_cost, alternative_cost });
const cost = (alternative_cost: string, available: boolean, source = "keyword") => ({ alternative_cost, available, source });

test.each([
  ["flashback in the graveyard", [option("Flashback")], cost("Flashback", true), true],
  ["harmonize in the graveyard, not payable", [option("Harmonize")], cost("Harmonize", false), true],
  ["spectacle in hand, not payable", [option("Spectacle")], cost("Spectacle", false), true],
  ["evoke in hand", [option("Evoke")], cost("Evoke", true), true],
  ["overload in hand, not payable", [option("Overload")], cost("Overload", false), true],
  ["flashback of a card in hand", [option("Evoke")], cost("Flashback", false), false],
  ["a printed cost, not payable", undefined, cost("Force of Will", false, "printed"), true],
])("an alternative cost is listed: %s", (_, cast_options, alternative, listed) => {
  const found = alternativesFor({ cast_options } as never, { alternative_costs: [alternative] } as never);
  expect(found).toHaveLength(listed ? 1 : 0);
});

test("cycling with a sacrifice cost asks which permanent, and Cancel sends nothing", async () => {
  const card = {
    ...spell("Cycling - Sacrifice a land"),
    special_actions: {
      cycling: [{ index: 0, keyword: "Cycling", cost: "Sacrifice a land", sacrifice: { count: 1, candidates: [{ id: "bear", name: "bear" }] } }],
    },
  };
  const g = game(card, {});
  const cycle = async () => {
    void g.controller.tapCard("s", { direct: true });
    await g.settle();
    void g.controller.choose("cycle");
    await g.settle();
  };
  await cycle();
  expect(g.controller.main()!.disabled).toBe(true);
  g.controller.cancel();
  await g.settle();
  expect(g.sent()).toHaveLength(0);
  await cycle();
  void g.controller.tapCard("bear");
  await g.settle();
  void g.controller.pressMain();
  await g.settle();
  expect(g.sent()).toEqual([expect.objectContaining({ card_id: "s", ability_index: 0, sacrificing: ["bear"] })]);
});

test("two cycling abilities are told apart by their keywords", () => {
  const offers = ["Islandcycling", "Swampcycling"].map((keyword, index) => ({ index, keyword, cost: "{2}" }));
  const items = menus.handMenuItems({ kind: "menu", isLand: true, cycling: offers }, spell("") as never, null);
  expect(items.map((i) => i.label)).toEqual(["Play", "Islandcycling", "Swampcycling"]);
});
