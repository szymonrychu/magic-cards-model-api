// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, test } from "vitest";
import { PlayerPanel } from "./PlayerPanel";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

test("limited mana is its own chip, and a tap reads the limit", async () => {
  const element = document.body.appendChild(document.createElement("div"));
  const root = createRoot(element);
  const player = {
    username: "me",
    life: 20,
    counters: {},
    mana_pool: { floating: { C: 3 }, restricted: [{ restriction: { text: "Eldrazi only.", understood: true }, amounts: { C: 2 } }] },
    hand_count: 0,
    library_count: 0,
    graveyard_count: 0,
  };
  await act(async () => root.render(<PlayerPanel player={player} side="my" area={{ x: 0, y: 0, w: 400, h: 120 }} font={14} exiled={0} />));
  expect([...element.querySelectorAll(".mana")].map((chip) => chip.textContent)).toEqual(["1", "2"]);
  await act(async () => element.querySelector<HTMLButtonElement>(".mana-limited")!.click());
  expect(document.querySelector('[data-testid="mana-limit"]')!.textContent).toContain("2 C: Eldrazi only.");
  await act(async () => root.unmount());
});
