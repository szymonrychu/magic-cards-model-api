// @vitest-environment jsdom
// A live game that can not be ended, or not be opened.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { GamesList, useGames } from "./Games";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

afterEach(() => {
  document.body.innerHTML = "";
  vi.unstubAllGlobals();
});

function Page() {
  return <GamesList games={useGames()} />;
}

test("an unopenable game offers End and never Open, and a refused End keeps the row and says why", async () => {
  const listed = { game_id: "g1", players: ["me", "them"], turn_number: 3, seats: { me: "u" }, agents: {}, unloadable: "saved by an older engine" };
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    if (init.method === "DELETE") return new Response(JSON.stringify({ detail: "not your game" }), { status: 403 });
    return new Response(JSON.stringify(url.includes("/games") ? { games: [listed] } : {}));
  });
  const element = document.body.appendChild(document.createElement("div"));
  const root = createRoot(element);
  await act(async () => root.render(<Page />));
  const row = () => element.querySelector('[data-testid="game-g1"]')!;
  const buttons = () => [...row().querySelectorAll("button")].map((b) => b.textContent);
  expect(buttons()).toEqual(["End"]);
  for (let press = 0; press < 2; press++) await act(async () => row().querySelector("button")!.click());
  expect(row()).not.toBeNull();
  expect(element.querySelector(".lb-err")!.textContent).toContain("not your game");
  await act(async () => root.unmount());
});
