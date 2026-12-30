// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, test } from "vitest";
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

test("an ability on the stack says whether it was triggered or activated", async () => {
  const ability = (id: string, activation: string) => ({ id, name: id, kind: "ability", controller: "alice", zone: "stack", text: "Draw a card.", target_refs: [], activation });
  const board = { ...(saved as unknown as Board), pending_decision: null, you: "alice", stack: [ability("Cat", "triggered"), ability("Ball", "activated")] } as unknown as Board;
  const element = document.body.appendChild(document.createElement("div"));
  const state = { action: null, combatDraft: {}, decisionDraft: {} } as never;
  await act(async () => createRoot(element).render(<StackPanel inspect={() => {}} board={board} state={state} />));
  expect([...element.querySelectorAll(".stack-whose")].map((e) => e.textContent)).toEqual(["You - Triggered", "You - Activated"]);
});
