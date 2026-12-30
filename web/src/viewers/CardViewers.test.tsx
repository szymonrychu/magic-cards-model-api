// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, test, vi } from "vitest";
import type { Controller } from "../game/controller";
import { CardViewers } from "./CardViewers";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

test("an exiled card is labelled with its pile, and bookkeeping piles are not", async () => {
  vi.stubGlobal("matchMedia", () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
  const exiled = (id: string, marker: string) => ({ id, name: id, owner: "me", zone: "exile", face_up: true, tapped: false, type_line: "Instant", exile_pile: { marker } });
  const board = { you: "me", exile: [exiled("Opt", "foretold"), exiled("Shock", "linked")] };
  const state = {};
  const controller = { subscribe: () => () => {}, getState: () => state, board: () => board } as unknown as Controller;
  const element = document.body.appendChild(document.createElement("div"));
  await act(async () => createRoot(element).render(<CardViewers controller={controller} request={{ zone: "exile", player: "me" }} onClose={() => {}} />));
  expect([...element.querySelectorAll(".tile-note")].map((e) => e.textContent)).toEqual(["Foretold"]);
});
