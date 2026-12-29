// @vitest-environment jsdom
// Every kind the engine can ask, through the real component, on a real board
// (scripts/capture_question_payloads.py): the answer it sends.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import type { Board } from "../api/types";
import { createController } from "../game/controller";
import { localRules } from "../game/rules";
import type { BoardSink } from "../game/source";
import { combat } from "../logic/combat";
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

async function open(kind: string) {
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
  pay_energy: async (g) => {
    expect((g.one("[data-testid=decision-confirm]") as HTMLButtonElement).disabled).toBe(true);
    expect(g.element.textContent).toContain("You cannot pay this");
    await g.click("[data-testid=decision-secondary]");
    expect(answered(g)).toEqual({ accept: false });
  },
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
    const [a, b, c] = g.question.cards!;
    await g.click('[data-lane="kept"] [aria-label^="Move"][aria-label$="later"]:not(:disabled)');
    await g.confirm();
    expect(answered(g)).toEqual({ moved: [], top_order: [b, a, c] });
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
  assign_combat_damage: async (g) => {
    const confirm = g.one("[data-testid=decision-confirm]") as HTMLButtonElement;
    expect(confirm.disabled).toBe(true);
    for (let i = 0; i < g.question.amount!; i++) await g.click('[aria-label^="More damage"]');
    await g.confirm();
    expect(answered(g)).toEqual({ damage: [{ target: g.question.targets![0].id, amount: g.question.amount }] });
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
