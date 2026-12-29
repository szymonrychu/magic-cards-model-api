// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import type { Board } from "../api/types";
import type { Controller } from "../game/controller";
import { GameOver } from "./GameOver";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const board = { game_id: "g", you: "me", winner: "me", drawn: false, conceded: [], players: [{ username: "me", life: 3, counters: {} }, { username: "them", life: 0, counters: {} }] } as unknown as Board;
const controller = { gameId: "g", uid: "u" } as unknown as Controller;
const reply = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

async function shown() {
  const element = document.body.appendChild(document.createElement("div"));
  await act(async () => createRoot(element).render(<GameOver controller={controller} board={board} />));
  return (id: string) => element.querySelector<HTMLButtonElement>(`[data-testid="${id}"]`);
}

test("a failed read of the matches is read again", async () => {
  vi.useFakeTimers();
  let reads = 0;
  vi.stubGlobal("fetch", async (url: string) => {
    if (!url.includes("/me/matches")) return reply({ seats: [] });
    return (reads += 1) === 1 ? reply({}, 502) : reply({ matches: [{ match_id: "m", status: "between", games: [{ game_id: "g", game_number: 1 }] }] });
  });
  const find = await shown();
  await act(async () => void (await vi.advanceTimersByTimeAsync(5000)));
  expect(find("next-game")).not.toBeNull();
});

test("a rematch whose answer was lost opens the game that was made", async () => {
  let posts = 0;
  const games: object[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    if (url.includes("/me/")) return reply({}, 404);
    if (url.includes("/seats")) return reply({ seats: [{ player: "me", decklist: "d" }, { player: "them", decklist: "d" }] });
    if (init.method !== "POST") return reply({ games });
    posts += 1;
    games.push({ game_id: "n", players: ["me", "them"], is_over: false, seats: { me: "x" } });
    throw new TypeError("Failed to fetch");
  });
  const assign = vi.fn();
  vi.stubGlobal("location", { ...window.location, assign });
  const find = await shown();
  await act(async () => find("rematch")!.click());
  await act(async () => find("rematch")!.click());
  expect(posts).toBe(1);
  expect(assign).toHaveBeenCalledWith(expect.stringContaining("n"));
});
