// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, test, vi } from "vitest";
import type { Board } from "../api/types";
import { createController } from "../game/controller";
import { localRules } from "../game/rules";
import type { BoardSink } from "../game/source";
import saved from "../questions/payloads/pay_mana.json";
import { StackPanel } from "./StackPanel";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

test("the server's first stack object is the top: listed first and resolved next", async () => {
  const object = (id: string, name: string) => ({ id, name, kind: "spell", controller: "alice", zone: "stack", face_up: true, target_refs: [] });
  const board = {
    ...(saved as unknown as Board),
    pending_decision: null,
    you: "alice",
    active_player: "alice",
    priority_holder: "alice",
    stack: [object("later", "Shock"), object("earlier", "Opt")],
  } as unknown as Board;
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
  await act(async () => {
    sink.board(sink.ticket(), board);
    createRoot(element).render(<StackPanel controller={controller} board={board} state={controller.getState()} />);
  });
  expect([...element.querySelectorAll("[data-stack-row]")].map((row) => row.getAttribute("data-stack-row"))).toEqual(["later", "earlier"]);
  expect(controller.main()!.label).toBe("Resolve Shock");
});

test("Resolve next passes nothing when the top changed under the pressing finger", async () => {
  const object = (id: string) => ({ id, name: id, kind: "spell", controller: "alice", zone: "stack", face_up: true, target_refs: [] });
  const board = (...ids: string[]) =>
    ({ ...(saved as unknown as Board), pending_decision: null, you: "alice", active_player: "alice", priority_holder: "alice", stack: ids.map(object) }) as unknown as Board;
  const passed: string[] = [];
  vi.stubGlobal("fetch", async (url: string) => {
    if (url.includes("pass-priority")) passed.push(url);
    return new Response("{}");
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
  const root = createRoot(element);
  const show = (next: Board) =>
    act(async () => {
      sink.board(sink.ticket(), next);
      root.render(<StackPanel controller={controller} board={next} state={controller.getState()} />);
    });
  const button = () => element.querySelector<HTMLElement>("[data-testid=resolve-next]")!;
  await show(board("Opt"));
  button().dispatchEvent(new MouseEvent("pointerdown", { bubbles: true }));
  await show(board("Shock", "Opt"));
  await act(async () => button().click());
  expect(passed).toEqual([]);
  await act(async () => {
    button().dispatchEvent(new MouseEvent("pointerdown", { bubbles: true }));
    button().click();
  });
  expect(passed.length).toBe(1);
  vi.unstubAllGlobals();
});
