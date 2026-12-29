// @vitest-environment jsdom
// Every kind the engine can ask, through the real component, on a real board
// (scripts/capture_question_payloads.py): the answer it sends.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import type { Board } from "../api/types";
import { aimOf } from "../arrows/specs";
import { createController } from "../game/controller";
import { localRules } from "../game/rules";
import type { BoardSink } from "../game/source";
import { combat } from "../logic/combat";
import { HOLD_MS } from "../play/gesture";
import { QuestionHost } from "./QuestionHost";
import { WIDGET_BY_KIND } from "./kinds";

const payloads = import.meta.glob<{ default: Board }>("./payloads/*.json", { eager: true });
const boardOf = (kind: string) => structuredClone(payloads[`./payloads/${kind}.json`].default);

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
afterEach(async () => {
  await act(async () => root?.unmount());
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

async function open(kind: string, patch: (board: Board) => void = () => {}) {
  const posts: Array<{ path: string; body: Record<string, unknown> }> = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    const path = url.split("/games/")[1]?.split("?")[0].replace(/^g\//, "") ?? url;
    if (init.method === "POST" && path !== "decide-forced") posts.push({ path, body: JSON.parse(init.body as string) });
    return new Response("{}", { status: 200 });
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
  const element = document.body.appendChild(document.createElement("div"));
  root = createRoot(element);
  const board = boardOf(kind);
  patch(board);
  await act(async () => {
    sink.board(sink.ticket(), board);
    root!.render(<QuestionHost controller={controller} />);
  });
  const one = (selector: string) => {
    const found = element.querySelector<HTMLElement>(selector);
    if (!found) throw new Error(`nothing matches ${selector} in ${element.textContent}`);
    return found;
  };
  const click = async (selector: string) => act(async () => one(selector).click());
  const confirm = () => click("[data-testid=decision-confirm]");
  return { controller, element, one, click, confirm, board, sent: () => posts.at(-1)!, question: board.pending_decision! };
}

type Game = Awaited<ReturnType<typeof open>>;

const answered = (g: Game) => {
  const { player, generation, ...answer } = g.sent().body;
  expect(g.sent().path).toBe("decide");
  expect(player).toBe(g.question.player);
  expect(generation).toBe(g.question.generation ?? undefined);
  return answer;
};

const yes = (answer: object) => async (g: Game) => {
  await g.confirm();
  expect(answered(g)).toEqual(answer);
};
const number = (field: string) => async (g: Game) => {
  await g.click('[aria-label="More amount"]');
  await g.confirm();
  expect(answered(g)).toEqual({ [field]: 1 });
};

const CASES: Record<string, (g: Game) => Promise<void>> = {
  may: yes({ accept: true }),
  pay_life: yes({ accept: true }),
  pay_energy: yes({ accept: true }),
  pay_mana: yes({ accept: true }),
  mulligan: yes({ accept: true }),
  opening_hand_action: yes({ accept: true }),
  put_on_top_or_bottom: yes({ top: true }),
  put_into_hand_or_graveyard: yes({ to_hand: true }),
  choose_pile: async (g) => {
    expect(g.element.textContent).toContain("Savannah Lions");
    await g.confirm();
    expect(answered(g)).toEqual({ pile_one: true });
  },
  pay_energy_amount: number("energy_amount"),
  pay_life_amount: number("life_amount"),
  choose_an_amount: number("amount"),
  choose_a_mode: async (g) => {
    await g.click(".options button:nth-of-type(2)");
    await g.confirm();
    expect(answered(g)).toEqual({ choice: g.question.options![1] });
  },
  choose_a_quality: async (g) => {
    await g.click(".options button:nth-of-type(2)");
    expect(g.one("[data-testid=decision-confirm]").textContent).toBe("Choose Blue");
    await g.confirm();
    expect(answered(g)).toEqual({ choice: "U" });
  },
  choose_players: async (g) => {
    await g.click(".options button:nth-of-type(2)");
    await g.confirm();
    expect(answered(g)).toEqual({ usernames: ["bob"] });
  },
  choose_cards: async (g) => {
    await g.click(".grid [data-pick]");
    expect(g.one("[data-testid=decision-confirm]").textContent).toBe("Choose Grizzly Bears");
    await g.confirm();
    expect(answered(g)).toEqual({ card_ids: g.question.cards });
  },
  dredge: async (g) => {
    await g.click(".grid [data-pick]");
    await g.confirm();
    expect(answered(g)).toEqual({ card_ids: g.question.cards });
  },
  scry: async (g) => {
    const [first, second] = g.question.cards!;
    await g.click('[data-lane="kept"] .lane-card');
    await g.confirm();
    expect(answered(g)).toEqual({ moved: [first], top_order: [second] });
  },
  surveil: async (g) => {
    const [a, b, ...rest] = g.question.cards!;
    await g.click('[data-lane="kept"] [aria-label^="Move"][aria-label$="later"]:not(:disabled)');
    await g.confirm();
    expect(answered(g)).toEqual({ moved: [], top_order: [b, a, ...rest] });
  },
  order_triggers: async (g) => {
    // the engine reads the bottom of the stack first; the lane reads the other way
    await g.confirm();
    expect(answered(g)).toEqual({ order: [...g.question.cards!].reverse() });
  },
  choose_targets: async (g) => {
    const target = g.question.targets![0];
    // a tap on a card that was not offered adds nothing
    await act(async () => void g.controller.tapCard(g.board.battlefield.find((c) => c.id !== target.id)!.id!));
    await act(async () => void g.controller.tapCard(target.id));
    await g.confirm();
    expect(answered(g)).toEqual({ targets: [target.id] });
  },
  declare_attackers: async (g) => {
    await g.click("[data-testid=attack-all]");
    expect(g.one("[data-testid=decision-confirm]").textContent).toBe("Attack with 2");
    await g.confirm();
    expect(g.sent().path).toBe("actions/attack");
    expect((g.sent().body.attackers as unknown[]).length).toBe(2);
  },
  declare_blockers: async (g) => {
    const blocker = combat.blockCandidates(g.board)[0].id!;
    const attacker = g.board.combat.attacks![0].attacker;
    await act(async () => void g.controller.tapCard(blocker));
    await act(async () => void g.controller.tapCard(attacker));
    await g.confirm();
    expect(g.sent()).toEqual({
      path: "actions/declare-blockers",
      body: { player: g.question.player, blocks: [{ blocker, blocked: attacker }] },
    });
  },
  // it opens split legally: lethal in order, the rest tramples over
  assign_combat_damage: async (g) => {
    const [first, second, player] = g.question.targets!;
    await g.confirm();
    expect(answered(g)).toEqual({
      damage: [
        { target: first.id, amount: 2 },
        { target: second.id, amount: 1 },
        { target: player.id, amount: 1 },
      ],
    });
  },
};

test("a case and a payload for every kind", () => {
  expect(Object.keys(CASES).sort()).toEqual(Object.keys(WIDGET_BY_KIND).sort());
  expect(Object.keys(payloads).length).toBe(Object.keys(WIDGET_BY_KIND).length);
});

test.each(Object.keys(CASES))("%s", async (kind) => {
  const game = await open(kind);
  expect(game.question.kind).toBe(kind);
  await CASES[kind](game);
});

test("a blocker that needs no damage does not take what tramples over", async () => {
  const game = await open("assign_combat_damage", (b) => (b.pending_decision!.lethal_damage = [2, 0, 0]));
  const [first, , player] = game.question.targets!;
  await game.confirm();
  expect(answered(game)).toEqual({ damage: [{ target: first.id, amount: 2 }, { target: player.id, amount: 2 }] });
});

test("the player can change the split", async () => {
  const game = await open("assign_combat_damage");
  const [first, second, player] = game.question.targets!;
  await game.click(".divide li:nth-of-type(1) [aria-label^=Less]");
  await game.click(".divide li:nth-of-type(3) [aria-label^=More]");
  await game.confirm();
  expect(answered(game)).toEqual({
    damage: [
      { target: first.id, amount: 1 },
      { target: second.id, amount: 1 },
      { target: player.id, amount: 2 },
    ],
  });
});

test("a cost that can not be paid has its Yes off", async () => {
  const game = await open("pay_energy", (b) => (b.pending_decision!.affirmative_is_legal = false));
  expect((game.one("[data-testid=decision-confirm]") as HTMLButtonElement).disabled).toBe(true);
  expect(game.element.textContent).toContain("You cannot pay this");
});

test("the main button, Space, yes and no bring a folded question back and never answer it", async () => {
  const game = await open("may");
  for (const press of [game.controller.pressMain, () => game.controller.answer(true), () => game.controller.answer(false)]) {
    await game.click("[data-testid=decision-fold]");
    await act(async () => void press());
    expect(game.controller.getState().folded).toBe(false);
  }
  expect(() => game.sent().body).toThrow();
});

test("a question that opens leaves the keyboard with whoever is typing", async () => {
  const field = document.body.appendChild(document.createElement("input"));
  field.focus();
  await open("scry");
  expect(document.activeElement).toBe(field);
});

test("equal cards of the two players are two tiles that say whose they are", async () => {
  const game = await open("choose_targets", (b) => {
    const card = b.battlefield[0];
    for (const [id, owner] of [["mine", b.you!], ["his", "bob"]]) {
      b.graveyards[owner] = [{ ...card, id, owner, controller: owner, zone: "graveyard", name: "Lightning Bolt" }];
    }
    b.pending_decision!.targets = ["mine", "his"].map((id) => ({ id, kind: "card", name: "Lightning Bolt" }));
  });
  const labels = [...game.element.querySelectorAll(".tile-hit")].map((e) => e.getAttribute("aria-label"));
  expect(labels).toEqual([expect.stringContaining("yours"), expect.stringContaining("theirs")]);
});

test("a long press on a searched card shows it whole and does not pick it", async () => {
  const game = await open("choose_cards");
  const tile = game.one(".grid [data-pick]");
  vi.useFakeTimers();
  await act(async () => {
    tile.dispatchEvent(new MouseEvent("pointerdown", { bubbles: true, button: 0 }));
    vi.advanceTimersByTime(HOLD_MS);
  });
  vi.useRealTimers();
  await act(async () => tile.click());
  expect(document.querySelector("[data-testid=card-preview]")).not.toBeNull();
  expect(tile.getAttribute("aria-pressed")).toBe("false");
});

test("a press that began before the window's answer changed does not give it", async () => {
  const game = await open("declare_attackers");
  const button = game.one("[data-testid=decision-confirm]");
  await act(async () => void button.dispatchEvent(new MouseEvent("pointerdown", { bubbles: true })));
  await game.click("[data-testid=attack-all]");
  await game.confirm();
  expect(() => game.sent().body).toThrow();
});

test("Reset targets takes the choice back, and the arrow follows again", async () => {
  const game = await open("choose_targets", (b) => (b.pending_decision!.source_card_id ??= b.battlefield[0].id!));
  const follows = () => aimOf(game.board, game.controller.getState())!.follow;
  await act(async () => void game.controller.tapCard(game.question.targets![0].id));
  expect(follows()).toBe(false);
  await game.click("[data-testid=reset-targets]");
  expect(game.controller.getState().decisionDraft.targets).toEqual([]);
  expect(follows()).toBe(true);
});
