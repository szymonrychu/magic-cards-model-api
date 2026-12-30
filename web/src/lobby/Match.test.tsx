// @vitest-environment jsdom
// Start and the list of AI models: no game before the page can show its model.
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { Lobby } from "./Lobby";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
beforeEach(() => void vi.useFakeTimers());
afterEach(async () => {
  await act(async () => root?.unmount());
  document.body.innerHTML = "";
  localStorage.clear();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const listed = { pairs: [{ model: "claude-sonnet-5", effort: "high" }] };
const answer = () => new Response(JSON.stringify(listed));

const wait = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));

async function open(seatPairs: () => Promise<Response>) {
  const games: { players: { model?: string; effort?: string }[] }[] = [];
  const json = (body: unknown) => new Response(JSON.stringify(body));
  const deck = (file: string) => ({ file, name: file, fingerprint: file });
  vi.stubGlobal("fetch", async (input: string, init: RequestInit = {}) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path.endsWith("/seat-pairs")) return seatPairs();
    if (path.endsWith("/deck-facts")) return json({ decks: [deck("a"), deck("b")] });
    if (path.includes("/me/")) return new Response("{}", { status: 404 });
    if (path.includes("/decks/validate")) return json({ valid: true, errors: [], warnings: [], support_warnings: [] });
    if (path.includes("/decks/")) return json({ text: "60 Island" });
    if (path.endsWith("/games") && init.method === "POST") games.push(JSON.parse(init.body as string));
    if (path.endsWith("/places")) return json({});
    return json({ games: [], game_id: "g", seat_uids: {} });
  });
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  const element = document.body.appendChild(document.createElement("div"));
  root = createRoot(element);
  await act(async () => root!.render(<Lobby buildId="test" />));
  await wait(1000);
  const start = () => element.querySelector<HTMLButtonElement>("[data-testid=start-game]")!;
  const press = async () => {
    await act(async () => start().click());
    await wait(100);
  };
  return { element, games, start, press };
}

test("Start waits for a late list of AI models and names the model shown", async () => {
  let arrive!: () => void;
  const late = new Promise<void>((done) => (arrive = done));
  const page = await open(() => late.then(answer));
  expect(page.start().disabled).toBe(true);
  await act(async () => arrive());
  await wait(100);
  await page.press();
  expect(page.games[0].players[1]).toMatchObject(listed.pairs[0]);
});

test("a failed read of the list is said, tried again, and Start waits for it", async () => {
  let up = false;
  const page = await open(async () => (up ? answer() : new Response("{}", { status: 500 })));
  expect(page.element.textContent).toContain("The list of AI models could not be read. Trying again.");
  expect(page.start().disabled).toBe(true);
  up = true;
  await wait(5000);
  await page.press();
  expect(page.games[0].players[1]).toMatchObject(listed.pairs[0]);
});

test("a read of the list that hangs is given up and tried again", async () => {
  let up = false;
  const page = await open(() => (up ? Promise.resolve(answer()) : new Promise<Response>(() => {})));
  await wait(10_000);
  expect(page.element.textContent).toContain("The list of AI models could not be read. Trying again.");
  up = true;
  await wait(15_000);
  await page.press();
  expect(page.games[0].players[1]).toMatchObject(listed.pairs[0]);
});
