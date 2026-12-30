// The guards against late answers, double presses and stale boards.
import { afterEach, expect, test, vi } from "vitest";
import { createController, SEND_MS, UNSEEN_MS } from "./controller";
import { localRules } from "./rules";
import { pollingSource, type BoardSink } from "./source";

type Call = { method: string; path: string; body: Record<string, unknown>; answer(json: unknown, etag?: string): void; fail(): void };

/** Every request waits for the test to answer it. */
function server() {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", (url: string, init: RequestInit) => {
    return new Promise((resolve, reject) => {
      calls.push({
        method: init.method ?? "GET",
        path: url,
        body: init.body ? JSON.parse(init.body as string) : (init.headers as Record<string, unknown>),
        fail: () => reject(new TypeError("Failed to fetch")),
        answer: (json, etag) =>
          resolve(new Response(json === 304 ? null : JSON.stringify(json), { status: json === 304 ? 304 : 200, headers: etag ? { ETag: etag } : {} })),
      });
    });
  });
  const sent = (part: string) => calls.filter((c) => c.path.includes(part));
  return { calls, sent, last: (part: string) => sent(part).at(-1)! };
}

const tick = () => new Promise((resolve) => setTimeout(resolve));

const card = { id: "bolt", name: "Bolt", type_line: "Instant", zone: "hand", cast: { needs_x: true } };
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
  hands: { me: [card] },
  graveyards: {},
  play_permissions: {},
  combat: {},
  drawn: false,
  winner: null,
  pending_decision: null,
  ...extra,
});

/** A controller whose boards the test hands in itself. */
function game() {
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
  sink.board(sink.ticket(), board() as never);
  return { controller, sink };
}

afterEach(() => vi.unstubAllGlobals());

test("drops a board read that overlaps our request or is older than the one shown", async () => {
  const api = server();
  const { controller, sink } = game();
  const overlapped = sink.ticket();
  void controller.pass();
  expect(sink.board(overlapped, board({ step: "stale" }) as never)).toBe(false);

  const older = sink.ticket();
  const newer = sink.ticket();
  sink.board(newer, board({ step: "end" }) as never);
  expect(sink.board(older, board({ step: "stale" }) as never)).toBe(false);
  expect(controller.board()!.step).toBe("end");
  api.last("pass-priority").answer({ allowed: true });
});

test("asks again for a board it dropped instead of calling it unchanged", async () => {
  const api = server();
  const controller = createController({ gameId: "g", uid: "u", aiUid: "a", source: pollingSource("g", "u") });
  void controller.refresh();
  void controller.passForAiSeat("them");
  api.sent("/games/g?uid")[0].answer(board(), '"v1"');
  await tick();
  void controller.refresh();
  expect(api.last("/games/g?uid").body).not.toHaveProperty("If-None-Match");
});

test("sends a double press once", async () => {
  const api = server();
  const { controller } = game();
  void controller.pass();
  void controller.pass();
  expect(api.sent("pass-priority")).toHaveLength(1);
});

test("a refusal for a cancelled cast does not bring it back", async () => {
  const api = server();
  const { controller } = game();
  void controller.tapCard("bolt", { direct: true });
  api.last("affordances").answer({ targets_anything: false, requirements: [], candidates: [] });
  await tick();
  void controller.cast.setX(2);
  api.last("affordances").answer({ targets_anything: false, requirements: [], candidates: [] });
  await tick();
  const probe = api.last("actions/cast");
  expect(probe.body.dry_run).toBe(true);
  controller.cancel();
  probe.answer({ allowed: false, reason: "cannot pay" });
  await tick();
  expect(controller.getState().action).toBeNull();
  expect(api.sent("actions/cast")).toHaveLength(1);
});

test("drops the dry run of an X that has changed since", async () => {
  const api = server();
  const { controller } = game();
  void controller.tapCard("bolt", { direct: true });
  api.last("affordances").answer({ targets_anything: false, requirements: [], candidates: [] });
  await tick();
  void controller.cast.setX(2);
  api.last("affordances").answer({ targets_anything: false, requirements: [], candidates: [] });
  await tick();
  const forTwo = api.last("actions/cast");
  void controller.cast.setX(3);
  forTwo.answer({ allowed: true });
  await tick();
  expect(api.sent("actions/cast")).toHaveLength(1);
});

test("answers the question a command paused on, by its number, before a board shows it", async () => {
  const api = server();
  const { controller, sink } = game();
  void controller.pass();
  const pending = { kind: "may", player: "me", prompt: "?", generation: 7 };
  api.last("pass-priority").answer({ allowed: null, paused: true, pending_decision: pending });
  await tick();
  // a person reads the question first
  await new Promise((done) => setTimeout(done, UNSEEN_MS));
  void controller.decide();
  expect(api.last("/decide").body).toMatchObject({ generation: 7, accept: true });
  // A board read after the answer no longer has it: forgotten.
  api.last("/decide").answer({ accepted: true });
  await tick();
  sink.board(sink.ticket(), board() as never);
  expect(controller.question()).toBeNull();
});

const land = (tapped: boolean) => ({
  id: "b",
  name: "Mountain",
  controller: "me",
  tapped,
  zone: "battlefield",
  type_line: "Land",
  abilities: [{ index: 0, is_mana_ability: true, cost: "{T}" }],
});
const plain = { ...card, cast: {} };

test("a board read during the dry run does not freeze the cast, and no pass follows it", async () => {
  const api = server();
  const { controller, sink } = game();
  sink.board(sink.ticket(), board({ hands: { me: [plain] }, battlefield: [land(true)] }) as never);
  void controller.tapCard("bolt", { direct: true });
  const probe = api.last("actions/cast");
  sink.board(sink.ticket(), board({ hands: { me: [plain] }, battlefield: [land(false)] }) as never);
  probe.answer({ allowed: true });
  await tick();
  const cast = api.last("actions/cast");
  expect(cast.body).not.toHaveProperty("dry_run");
  cast.answer({ allowed: true });
  await tick();
  expect(controller.getState().action).toBeNull();
  expect(api.sent("pass-priority")).toHaveLength(0);
});

test("does not answer no attack while a creature can attack", async () => {
  const api = server();
  const { sink } = game();
  const bear = { id: "bear", name: "Bear", controller: "me", tapped: false, zone: "battlefield", type_line: "Creature" };
  const pending = { kind: "declare_attackers", player: "me", prompt: "?", generation: 1 };
  sink.board(sink.ticket(), board({ battlefield: [bear], pending_decision: pending }) as never);
  await tick();
  expect(api.sent("actions/attack")).toHaveLength(0);
});

test("keeps a choice made on a paused question when the board that shows it arrives", async () => {
  const api = server();
  const { controller, sink } = game();
  void controller.pass();
  const pending = { kind: "choose_cards", player: "me", prompt: "?", generation: 7, cards: ["x"] };
  api.last("pass-priority").answer({ allowed: null, paused: true, pending_decision: pending });
  await tick();
  controller.setDraft({ card_ids: ["x"] });
  sink.board(sink.ticket(), board({ pending_decision: pending }) as never);
  expect(controller.getState().decisionDraft).toEqual({ card_ids: ["x"] });
});

test("a double tap does not concede, and an armed concede does not stay", () => {
  vi.useFakeTimers();
  const api = server();
  const { controller, sink } = game();
  controller.concede();
  controller.concede();
  expect(api.sent("concede")).toHaveLength(0);
  vi.advanceTimersByTime(5000);
  expect(controller.getState().concedeArmed).toBe(false);
  controller.concede();
  sink.board(sink.ticket(), board({ step: "end" }) as never);
  expect(controller.getState().concedeArmed).toBe(false);
  controller.concede();
  vi.advanceTimersByTime(700);
  void controller.concede();
  expect(api.sent("concede")).toHaveLength(1);
  vi.useRealTimers();
});

test("an action that gets no answer is given up and not sent again", async () => {
  vi.useFakeTimers();
  const api = server();
  const { controller } = game();
  void controller.pass();
  await vi.advanceTimersByTimeAsync(SEND_MS);
  expect(controller.getState().busy).toBe(0);
  expect(controller.getState().notices).toHaveLength(1);
  expect(api.sent("pass-priority")).toHaveLength(1);
  vi.useRealTimers();
});

test("an unanswered cast leaves no strip behind, and can be made again by hand", async () => {
  vi.useFakeTimers();
  const api = server();
  const { controller } = game();
  const casts = () => api.sent("actions/cast").filter((c) => !c.body.dry_run);
  const cast = async () => {
    void controller.tapCard("bolt", { direct: true });
    api.last("affordances").answer({ targets_anything: false, requirements: [], candidates: [] });
    await vi.advanceTimersByTimeAsync(0);
    void controller.cast.setX(2);
    api.last("affordances").answer({ targets_anything: false, requirements: [], candidates: [] });
    await vi.advanceTimersByTimeAsync(0);
    api.last("actions/cast").answer({ allowed: true });
    await vi.advanceTimersByTimeAsync(0);
    void controller.cast.fire();
  };
  await cast();
  await vi.advanceTimersByTimeAsync(SEND_MS);
  expect(controller.getState().action).toBeNull();
  await cast();
  api.last("actions/cast").fail();
  await vi.advanceTimersByTimeAsync(0);
  expect(controller.getState().action).toBeNull();
  expect(casts()).toHaveLength(2);
  vi.useRealTimers();
});

test("a cast cancelled while keep priority is being set is not sent", async () => {
  const api = server();
  let kept!: (answer: { ok: boolean }) => void;
  let sink!: BoardSink;
  const controller = createController({
    gameId: "g",
    uid: "u",
    rules: { ...localRules(null), keepNext: () => new Promise((resolve) => (kept = resolve)) },
    source: (s) => {
      sink = s;
      return { refresh: async () => {}, start() {}, stop() {} };
    },
  });
  sink.board(sink.ticket(), board() as never);
  void controller.tapCard("bolt", { direct: true });
  api.last("affordances").answer({ targets_anything: false, requirements: [], candidates: [] });
  await tick();
  void controller.cast.setX(2);
  api.last("affordances").answer({ targets_anything: false, requirements: [], candidates: [] });
  await tick();
  api.last("actions/cast").answer({ allowed: true });
  await tick();
  controller.cast.holdPriority(false);
  void controller.cast.fire();
  expect(controller.getState().busy).toBe(1);
  controller.cancel();
  kept({ ok: true });
  await tick();
  expect(api.sent("actions/cast").filter((c) => !c.body.dry_run)).toEqual([]);
});

const pregame = (step: string, actor: string | null) => ({
  step,
  awaiting_mulligan: step === "mulligan" ? ["me"] : [],
  opening_hand_actor: actor,
  opening_hand_options: {},
  mulligans_taken: { me: 0 },
  cards_to_bottom: {},
  can_mulligan: { me: true },
});

test("a second press on Keep does not answer the opening hand unseen", async () => {
  const api = server();
  const { controller, sink } = game();
  sink.board(sink.ticket(), board({ pregame: pregame("mulligan", null) }) as never);
  await new Promise((done) => setTimeout(done, UNSEEN_MS));
  void controller.pressMain();
  api.last("mulligan").answer({ accepted: true });
  await tick();
  sink.board(sink.ticket(), board({ pregame: pregame("opening_hand", "me") }) as never);
  void controller.pressMain();
  expect(api.sent("opening-hand")).toHaveLength(0);
});

test("a question for the opponent swallows no press of ours", () => {
  const { controller, sink } = game();
  const ask = (player: string) => board({ pending_decision: { kind: "may", player, prompt: "?", generation: 3 } });
  sink.board(sink.ticket(), ask("them") as never);
  expect(controller.unseen()).toBe(false);
  sink.board(sink.ticket(), ask("me") as never);
  expect(controller.unseen()).toBe(true);
});

test("advice is recorded as approved before it is played, and a refused record plays nothing", async () => {
  const api = server();
  const { controller } = game();
  const proposal = (seq: number) => ({ seq, method: "POST", path: "/api/games/g/actions/play-land?uid=buddy", body: { card_id: "x" } });
  void controller.approveAdvice(proposal(4) as never);
  expect(api.sent("actions/play-land")).toHaveLength(0);
  api.last("advice/4/approve").answer({ allowed: false, reason: "too late" });
  await tick();
  expect(api.sent("actions/play-land")).toHaveLength(0);
  void controller.approveAdvice(proposal(5) as never);
  api.last("advice/5/approve").answer({ allowed: true });
  await tick();
  expect(api.last("actions/play-land").path).toContain("uid=u");
});

test("a second tap on a chosen target takes it back", async () => {
  vi.useFakeTimers();
  const api = server();
  const { controller } = game();
  void controller.tapCard("bolt", { direct: true });
  api.last("affordances").answer({
    targets_anything: true,
    understood: true,
    requirements: [{ phrase: "any target", count: 1, minimum: 1 }],
    candidates: [{ id: "them", requirements: [0] }],
  });
  await vi.advanceTimersByTimeAsync(0);
  void controller.tapTarget("them");
  expect(controller.getState().action!.slots[0].targets).toEqual(["them"]);
  void controller.tapTarget("them");
  expect(controller.getState().action!.slots[0].targets).toEqual([]);
  vi.useRealTimers();
});

test("an X spell is not cast before its X is chosen", async () => {
  const api = server();
  const { controller } = game();
  void controller.tapCard("bolt", { direct: true });
  api.last("affordances").answer({ targets_anything: false, requirements: [], candidates: [] });
  await tick();
  api.sent("actions/cast").forEach((c) => c.answer({ allowed: true }));
  await tick();
  expect(api.sent("actions/cast").filter((c) => !c.body.dry_run)).toEqual([]);
  expect(controller.getState().action!.xValue).toBeNull();
});

test("an answer the page gives by itself is sent once per question", () => {
  const api = server();
  const { sink } = game();
  const asked = board({ pending_decision: { kind: "may", player: "me", prompt: "?", generation: 2 } });
  sink.board(sink.ticket(), asked as never);
  sink.board(sink.ticket(), asked as never);
  sink.unchanged(sink.ticket());
  expect(api.sent("decide-forced")).toHaveLength(1);
});

test("an older log read does not land over a newer one", () => {
  const { controller, sink } = game();
  const older = sink.ticket();
  const newer = sink.ticket();
  sink.log(newer, 0, { log: [{ seq: 1 }, { seq: 2 }], last_seq: 2 } as never);
  sink.log(older, 0, { log: [{ seq: 1 }], last_seq: 1 } as never);
  expect(controller.getState().log).toEqual({ entries: [{ seq: 1 }, { seq: 2 }], lastSeq: 2 });
});

test("an expired answer is sent once, the board read again and the server's words shown", async () => {
  const posts: string[] = [];
  vi.stubGlobal("fetch", async (url: string) => {
    posts.push(url);
    return new Response(JSON.stringify({ expired: true, accepted: false, reason: "that question is gone" }), { status: 409 });
  });
  let sink!: BoardSink;
  const refresh = vi.fn(async () => {});
  const controller = createController({ gameId: "g", uid: "u", rules: { ...localRules(null), serverAnswers: () => true }, source: (s) => ((sink = s), { refresh, start() {}, stop() {} }) });
  sink.board(sink.ticket(), board({ pending_decision: { kind: "may", player: "me", prompt: "?", generation: 2 } }) as never);
  await new Promise((done) => setTimeout(done, UNSEEN_MS));
  await controller.decide();
  expect(posts.filter((url) => url.includes("/decide"))).toHaveLength(1);
  expect(refresh).toHaveBeenCalled();
  expect(controller.getState().notices.map((n) => n.text)).toEqual(["That question is gone"]);
  expect(controller.getState().connection).not.toContain("error");
});

test("a controlled player's spell is paid from their own sources", async () => {
  const api = server();
  const { controller, sink } = game();
  const source = (id: string, controller: string) => ({ ...land(false), id, controller });
  const theirs = { ...plain, id: "shock", owner: "them" };
  sink.board(
    sink.ticket(),
    board({ players: [{ username: "me" }, { username: "them", decisions_made_by: "me" }], hands: { me: [], them: [theirs] }, battlefield: [source("mine", "me"), source("their-land", "them")] }) as never,
  );
  void controller.tapCard("shock", { direct: true });
  const body = JSON.stringify(api.last("actions/cast").body);
  expect(body).toContain("their-land");
  expect(body).not.toContain('"mine"');
});

test("a source whose mana limit could not be read asks before it is tapped", () => {
  const api = server();
  const { controller, sink } = game();
  const abilities = [{ index: 0, is_mana_ability: true, cost: "{T}", text: "{T}: Add {C}.", restriction: { text: "Gibberish.", understood: false } }];
  sink.board(sink.ticket(), board({ battlefield: [{ ...land(false), abilities }] }) as never);
  void controller.tapCard("b", { direct: true });
  expect(controller.getState().menu!.items[0].sublabel).toBe("This mana cannot be used: its limit could not be read");
  expect(api.calls.filter((c) => c.method === "POST")).toHaveLength(0);
});

const bear = { id: "c", name: "Gear", controller: "me", zone: "battlefield", type_line: "Artifact - Equipment", abilities: [] };
const aimed = { targets: { slots: [{ candidates: ["bear Bear (battlefield, me)"] }] } };

test.each([
  ["equip", bear, { kind: "equip", ...aimed }, ["equip", "target:bear"], "equip", { target: "bear" }],
  ["level up", { ...bear, type_line: "Creature", keywords: ["Level up"] }, { kind: "level_up" }, ["level_up"], "level-up", {}],
  ["reconfigure", { ...bear, keywords: ["Reconfigure"] }, { kind: "reconfigure", ...aimed }, ["reconfigure", "target:bear"], "reconfigure", { target: "bear" }],
  ["unattach", { ...bear, keywords: ["Reconfigure"] }, { kind: "reconfigure", unattach: true }, ["unattach"], "reconfigure", {}],
  ["unlock a door", { ...bear, type_line: "Enchantment - Room" }, { kind: "unlock_door", door: "Cellar" }, ["unlock:Cellar"], "unlock-door", { door: "Cellar" }],
])("a permanent's menu sends %s", async (_, permanent, row, picks, route, fields) => {
  const api = server();
  const { controller, sink } = game();
  sink.board(sink.ticket(), board({ battlefield: [permanent] }) as never);
  void controller.tapCard("c");
  api.last("legal-actions").answer({ actions: [{ card_id: "c", ...row }], last_seq: 9 });
  await tick();
  for (const pick of picks) void controller.choose(pick);
  await tick();
  expect(api.last(`actions/${route}`).body).toEqual({ player: "me", card_id: "c", expected_seq: 9, ...fields });
});

test("a land is played from the hand", () => {
  const api = server();
  const { controller, sink } = game();
  sink.board(sink.ticket(), board({ hands: { me: [{ id: "f", name: "Forest", type_line: "Basic Land", zone: "hand" }] } }) as never);
  void controller.tapCard("f", { direct: true });
  expect(api.last("actions/play-land").body).toEqual({ player: "me", card_id: "f" });
});
