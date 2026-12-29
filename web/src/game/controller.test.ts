// The guards against late answers, double presses and stale boards.
import { afterEach, expect, test, vi } from "vitest";
import { createController } from "./controller";
import { localRules } from "./rules";
import { pollingSource, type BoardSink } from "./source";

type Call = { method: string; path: string; body: Record<string, unknown>; answer(json: unknown, etag?: string): void };

/** Every request waits for the test to answer it. */
function server() {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", (url: string, init: RequestInit) => {
    return new Promise((resolve) => {
      calls.push({
        method: init.method ?? "GET",
        path: url,
        body: init.body ? JSON.parse(init.body as string) : (init.headers as Record<string, unknown>),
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
  api.calls[0].answer(board(), '"v1"');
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
  void controller.decide();
  expect(api.last("/decide").body).toMatchObject({ generation: 7, accept: true });
  // A board read after the answer no longer has it: forgotten.
  api.last("/decide").answer({ accepted: true });
  await tick();
  sink.board(sink.ticket(), board() as never);
  expect(controller.question()).toBeNull();
});
