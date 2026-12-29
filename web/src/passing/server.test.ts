// The server keeps passing settings by game; the player's own follow them.
import { afterEach, expect, test, vi } from "vitest";
import { createServerPassing } from "./server";
import { createSettings } from "./settings";

afterEach(() => vi.unstubAllGlobals());

test("sends the player's settings once to a game that holds others", async () => {
  const own = { stops: { upkeep: "both" }, keep_priority: false };
  const storage = new Map([["mcm.settings.v1", JSON.stringify({ passing: own })]]);
  const sent: unknown[] = [];
  const view = { active: true, settings: { stops: {}, keep_priority: true }, run: null, one_time_stops: [] };
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    // no login
    if (url.includes("/me/")) return new Response("{}", { status: 404 });
    if (init.method === "PUT") sent.push(JSON.parse(init.body as string));
    return new Response(JSON.stringify(view));
  });
  const settings = createSettings("g", { getItem: (k) => storage.get(k) ?? null, setItem: (k, v) => void storage.set(k, v) } as Storage);
  const passing = createServerPassing("g", "u", settings);
  await passing.read!();
  await passing.read!();
  expect(sent).toEqual([own]);
});
