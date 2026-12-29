// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, test, vi } from "vitest";
import type { Controller } from "../game/controller";
import type { State } from "../game/store";
import type { Settings } from "../passing/settings";
import { Buddy } from "./Buddy";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const advice = (seq: number) => ({
  seq,
  action: "advice",
  detail: { player: "you", method: "POST", path: "/api/games/g/actions/cast", body: {}, summary: `Cast ${seq}`, based_on_seq: seq - 1 },
});

test("Do it plays only the proposal the finger went down on", async () => {
  const approveAdvice = vi.fn();
  const controller = { gameId: "g", approveAdvice, rules: { running: () => null } } as unknown as Controller;
  const settings = { muted: () => false } as unknown as Settings;
  const stateOf = (seq: number) => ({ busy: 0, action: null, ask: null, board: { you: "you" }, log: { entries: [advice(seq)] } }) as unknown as State;
  const element = document.body.appendChild(document.createElement("div"));
  element.innerHTML = '<div class="game-page"><button data-testid="main-button"></button><i class="safe-probe"></i></div><div></div>';
  const root = createRoot(element.lastElementChild!);
  const show = (seq: number) => act(async () => root.render(<Buddy controller={controller} state={stateOf(seq)} settings={settings} />));
  const doIt = () => element.querySelector<HTMLButtonElement>(".buddy .primary")!;
  await show(5);
  doIt().dispatchEvent(new Event("pointerdown", { bubbles: true }));
  await show(7);
  await act(async () => void doIt().dispatchEvent(new MouseEvent("click", { bubbles: true, detail: 1 })));
  expect(approveAdvice).not.toHaveBeenCalled();
});
