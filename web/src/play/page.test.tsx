// @vitest-environment jsdom
// The game page whole, over a faked server: what a key and a finger may send.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { rememberSeat } from "../game/seats";
import { GamePage } from "./GamePage";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
afterEach(async () => {
  await act(async () => root?.unmount());
  document.body.innerHTML = "";
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const player = (username: string) => ({
  username,
  life: 20,
  counters: {},
  mana_pool: { floating: {} },
  library_count: 50,
  graveyard_count: 0,
  hand_count: 0,
});

async function open(extra: object, log: object[] = [], affordance: object = {}) {
  const board = {
    game_id: "g",
    you: "me",
    players: [player("me"), player("them")],
    active_player: "me",
    priority_holder: "me",
    step: "precombat_main",
    turn_number: 2,
    battlefield: [],
    stack: [],
    exile: [],
    command: [],
    hands: { me: [] },
    graveyards: {},
    play_permissions: {},
    combat: {},
    ...extra,
  };
  const posts: string[] = [];
  const bodies: unknown[] = [];
  const json = (body: unknown) => new Response(JSON.stringify(body));
  vi.stubGlobal("fetch", async (input: string, init: RequestInit = {}) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path.endsWith("/events")) return new Response(new ReadableStream());
    if (init.method === "POST" && !JSON.parse((init.body as string) || "{}").dry_run) {
      posts.push(path.split("/games/g/")[1]);
      bodies.push(JSON.parse((init.body as string) || "{}"));
    }
    if (path.endsWith("/log")) return json({ log, last_seq: log.length ? 2 : 0 });
    if (path.endsWith("/playable")) return json({ playable: {} });
    if (path.endsWith("/passing") || path.endsWith("/passing/run")) return json({ active: true, run: null, one_time_stops: [], settings: { stops: {}, yields: [], auto_answers: [], keep_priority: true }, seq: 2 });
    if (path === "/api/games/g") return json(board);
    if (path.includes("/affordances/")) return json(affordance);
    return json({ allowed: true });
  });
  vi.stubGlobal("matchMedia", () => ({ matches: true, addEventListener() {}, removeEventListener() {} }));
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  // jsdom lays nothing out: a phone held upright
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(402);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(700);
  rememberSeat(localStorage, { gameId: "g", uid: "u", aiUid: null });
  const element = document.body.appendChild(document.createElement("div"));
  root = createRoot(element);
  await act(async () => root!.render(<GamePage gameId="g" />));
  const settle = () => act(async () => void (await new Promise((done) => setTimeout(done, 50))));
  await settle();
  await settle();
  return { element, board, posts, bodies, settle };
}

test("Space with 'Since you left' open sends nothing", async () => {
  localStorage.setItem("mcm.seen.g", "1");
  const page = await open({}, [{ seq: 2, action: "play_land", detail: { player: "them", card: "x" } }]);
  expect(page.element.querySelector("[data-testid=since-left]")).not.toBeNull();
  await act(async () => void dispatchEvent(new KeyboardEvent("keydown", { key: " ", code: "Space" })));
  await page.settle();
  expect(page.posts).toEqual([]);
});

test("a card playable from exile takes two taps of a finger", async () => {
  const card = { id: "land", name: "Forest", type_line: "Basic Land - Forest", zone: "exile" };
  const page = await open({ play_permissions: { me: [{ card, from_zone: "exile" }] } });
  const tap = async () => {
    const drawn = page.element.querySelector<HTMLElement>('[data-testid=my-hand] [data-card-id="land"]')!;
    await act(async () => {
      drawn.dispatchEvent(Object.assign(new MouseEvent("pointerdown", { bubbles: true }), { pointerType: "touch" }));
      drawn.dispatchEvent(new MouseEvent("pointerup", { bubbles: true }));
      drawn.click();
    });
    await page.settle();
  };
  await tap();
  expect(page.element.querySelector("[data-testid=menu-popup]")).toBeNull();
  expect(page.posts).toEqual([]);
  await tap();
  expect(page.posts.length + page.element.querySelectorAll("[data-testid=menu-popup]").length).toBeGreaterThan(0);
});

test("Space with a card's menu open sends nothing", async () => {
  const ability = (text: string) => ({ text, cost: "{1}", is_mana_ability: false });
  const card = { id: "c", name: "Golem", type_line: "Artifact Creature - Golem", zone: "battlefield", controller: "me", owner: "me", face_up: true, abilities: [ability("a"), ability("b")] };
  const page = await open({ battlefield: [card] });
  await act(async () => page.element.querySelector<HTMLElement>('[data-card-id="c"]')!.click());
  await page.settle();
  expect(page.element.querySelector("[data-testid=menu-popup]")).not.toBeNull();
  await act(async () => void dispatchEvent(new KeyboardEvent("keydown", { key: " ", code: "Space" })));
  await page.settle();
  expect(page.posts).toEqual([]);
});

test("the game ending closes the open menu", async () => {
  const page = await open({});
  await act(async () => void dispatchEvent(new KeyboardEvent("keydown", { key: "?" })));
  expect(page.element.querySelector(".sheet")).not.toBeNull();
  Object.assign(page.board, { winner: "them", conceded: ["me"] });
  await act(async () => void (await new Promise((done) => setTimeout(done, 1500))));
  expect(page.element.querySelectorAll(".sheet:not(.game-over)")).toHaveLength(0);
  expect(page.element.querySelector(".game-over")).not.toBeNull();
});

const mainButton = (element: HTMLElement) => element.querySelector<HTMLButtonElement>("[data-testid=main-button]")!;

test("the opening hand is kept in its window, not by the main button", async () => {
  const pregame = { step: "mulligan", awaiting_mulligan: ["me"], can_mulligan: { me: true }, cards_to_bottom: { me: 0 }, opening_hand_options: {} };
  const page = await open({ pregame });
  expect([...page.element.querySelectorAll(".question footer button")].map((b) => b.textContent)).toEqual(["Mulligan", "Keep hand"]);
  expect([mainButton(page.element).textContent, mainButton(page.element).disabled]).toEqual(["Answer above", true]);
  await act(async () => page.element.querySelector<HTMLElement>(".question footer .primary")!.click());
  await page.settle();
  expect(page.posts).toEqual(["pregame/mulligan"]);
});

test("a cast is decided in its strip", async () => {
  const card = { id: "c", name: "Golem", type_line: "Artifact Creature - Golem", zone: "battlefield", controller: "me", owner: "me", face_up: true, abilities: [{ text: "a", cost: "{1}", is_mana_ability: false, needs_x: true }] };
  const page = await open({ battlefield: [card] });
  await act(async () => page.element.querySelector<HTMLElement>('[data-card-id="c"]')!.click());
  await page.settle();
  expect([...page.element.querySelectorAll(".strip-foot button")].map((b) => b.textContent)).toEqual(["Cancel", "Activate"]);
  expect(mainButton(page.element).textContent).toBe("Answer above");
  await act(async () => page.element.querySelector<HTMLElement>(".strip-foot .primary")!.click());
  await page.settle();
  expect(page.posts).toEqual(["actions/activate"]);
});

test("a game that is gone offers its replay and the lobby", async () => {
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  vi.stubGlobal("fetch", async (input: string) => {
    const { pathname } = new URL(input, "http://localhost");
    if (pathname.endsWith("/review")) return new Response("{}");
    if (pathname === "/api/lobby/games") return new Response(JSON.stringify({ games: [] }));
    return new Response(JSON.stringify({ detail: "no game g" }), { status: 404 });
  });
  const element = document.body.appendChild(document.createElement("div"));
  root = createRoot(element);
  await act(async () => root!.render(<GamePage gameId="g" />));
  await act(async () => void (await new Promise((done) => setTimeout(done, 50))));
  expect(element.textContent).toContain("This game is over or no longer there.");
  expect([...element.querySelectorAll("a")].map((a) => a.getAttribute("href"))).toEqual(["/g/replay", "/"]);
  expect(element.textContent).not.toContain("HTTP");
});

const held = (id: string, name: string, owner: string) => ({ id, name, card_name: name, owner, controller: owner, zone: "hand", face_up: true, tapped: false, type_line: "Instant" });

test("their hand draws the cards we know first, and ours marks the ones they have seen", async () => {
  const page = await open({
    players: [player("me"), { ...player("them"), hand_count: 3 }],
    hands: { me: [held("m1", "Shock", "me"), held("m2", "Opt", "me")] },
    known_cards: { me: { hand: [held("t2", "Duress", "them"), held("t1", "Bolt", "them")], library: [], sideboard: [] } },
    hand_known_to_opponents: { me: ["m2"] },
  });
  const theirs = [...page.element.querySelector("[data-testid=opp-hand]")!.children];
  expect(theirs.map((e) => e.getAttribute("data-card-id"))).toEqual(["t1", "t2", null]);
  const seen = (id: string) => page.element.querySelector(`[data-testid=my-hand] [data-card-id=${id}]`)!;
  expect(seen("m2").querySelector(".card-eye")).not.toBeNull();
  expect(seen("m2").getAttribute("aria-label")).toContain("Your opponent has seen this card");
  expect(seen("m1").querySelector(".card-eye")).toBeNull();
});

test("a known card shows large under the mouse, within their count, and a known library card marks the pile", async () => {
  const theirs = held("t1", "Duress", "them");
  const page = await open({
    players: [player("me"), { ...player("them"), hand_count: 1 }],
    hands: { me: [] },
    known_cards: { me: { hand: [theirs, held("t2", "Bolt", "them")], library: [{ index_from_top: 0, card: held("l1", "Opt", "them") }], sideboard: [] } },
  });
  const tiles = page.element.querySelectorAll<HTMLElement>("[data-testid=opp-hand] [data-card-id]");
  expect(tiles).toHaveLength(1);
  expect(page.element.querySelector("[data-testid=opp-library]")!.getAttribute("aria-label")).toContain("some seen");
  const over = new MouseEvent("pointerover", { bubbles: true });
  Object.defineProperty(over, "pointerType", { value: "mouse" });
  await act(async () => void tiles[0].dispatchEvent(over));
  expect(page.element.querySelector("[data-testid=card-preview] h2")?.textContent).toBe(tiles[0].getAttribute("data-card-id") === "t1" ? "Duress" : "Bolt");
});

test("the hand of an opponent we control lies face up", async () => {
  const page = await open({
    players: [player("me"), { ...player("them"), hand_count: 2 }],
    hands: { me: [], them: [held("t1", "Duress", "them"), held("t2", "Bolt", "them")] },
    player_control: { them: "me" },
  });
  const tiles = [...page.element.querySelector("[data-testid=opp-hand]")!.children];
  expect(tiles.map((e) => e.getAttribute("data-card-id"))).toEqual(["t2", "t1"]);
});

test("a disabled alternative cost says why in words, not in a tooltip", async () => {
  const card = { ...held("m1", "Shock", "me"), mana_cost: "{X}{R}", cast: { needs_x: true }, cast_options: [{ keyword: "Spectacle", alternative_cost: "Spectacle", pays_mana_cost: false }] };
  const alternative = { index: 0, source: "keyword", keyword: "Spectacle", alternative_cost: "Spectacle", description: "{R}", available: false, unavailable: "no opponent of me has lost life this turn, so Shock cannot be cast for its Spectacle cost (CR 702.137a)", source_name: "Shock", candidates: [] };
  const page = await open({ hands: { me: [card] } }, [], { understood: true, candidates: [], alternative_costs: [alternative] });
  const click = async (selector: string) => {
    await act(async () => page.element.querySelector<HTMLElement>(selector)!.click());
    await page.settle();
  };
  // a finger raises the card first, the second tap casts it
  await click('[data-testid=my-hand] [data-card-id="m1"]');
  await click('[data-testid=my-hand] [data-card-id="m1"]');
  expect(page.element.querySelector(".strip-why")?.textContent).toBe("Spectacle: no opponent of me has lost life this turn, so Shock cannot be cast for its Spectacle cost");
});

test("key 6 yields through the turn", async () => {
  const page = await open({});
  await act(async () => void dispatchEvent(new KeyboardEvent("keydown", { key: "6", code: "Digit6" })));
  await page.settle();
  expect(page.bodies).toContainEqual(expect.objectContaining({ until: "yield_turn" }));
});
