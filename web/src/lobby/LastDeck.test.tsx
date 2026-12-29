// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { Lobby } from "./Lobby";
import { PICKS_KEY } from "./model";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | null = null;
afterEach(async () => {
  await act(async () => root?.unmount());
  document.body.innerHTML = "";
  localStorage.clear();
  vi.unstubAllGlobals();
});

async function open(played: string | null) {
  let arrive!: () => void;
  const late = new Promise<void>((done) => (arrive = done));
  const json = (body: unknown) => new Response(JSON.stringify(body));
  const deck = (name: string) => ({ file: `${name}.txt`, name, fingerprint: name });
  vi.stubGlobal("fetch", async (input: string) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path.endsWith("/me/results")) {
      await late;
      return json({ results: played ? [{ deck: { deck: played } }] : [] });
    }
    if (path.includes("/me/")) return new Response("{}", { status: 404 });
    if (path.endsWith("/deck-facts")) return json({ decks: ["boros_energy", "amulet", "burn"].map(deck) });
    if (path.endsWith("/seat-pairs")) return json({ pairs: [] });
    return json({ games: [], text: "60 Island", valid: true, errors: [], warnings: [] });
  });
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      disconnect() {}
    },
  );
  vi.stubGlobal("innerWidth", 390);
  vi.stubGlobal("innerHeight", 844);
  const element = document.body.appendChild(document.createElement("div"));
  root = createRoot(element);
  await act(async () => root!.render(<Lobby buildId="test" />));
  await act(async () => void (await new Promise((done) => setTimeout(done))));
  const hero = () => {
    const found = element.querySelector("[data-testid=hero]")!;
    return [found.querySelector("p")!.textContent, found.querySelector("h2")!.textContent];
  };
  const results = () =>
    act(async () => {
      arrive();
      await new Promise((done) => setTimeout(done));
    });
  return { element, hero, results };
}

test("with no stored pick the deck of the newest result is shown, once it is known", async () => {
  const page = await open("amulet");
  expect(page.hero()).toEqual(["Your deck", "boros_energy"]);
  await page.results();
  expect(page.hero()).toEqual(["Last played deck", "amulet"]);
});

test("a stored pick stays, and is not called the last played one when it is not", async () => {
  localStorage.setItem(PICKS_KEY, JSON.stringify({ me: "bundled:burn.txt" }));
  const page = await open("amulet");
  await page.results();
  expect(page.hero()).toEqual(["Your deck", "burn"]);
});

test("a pick made before the results arrive is kept", async () => {
  const page = await open("amulet");
  const tile = [...page.element.querySelectorAll<HTMLButtonElement>(".lb-tile")].find((b) => b.textContent!.startsWith("burn"))!;
  await act(async () => tile.click());
  await page.results();
  expect(page.element.textContent).toContain("burn");
  expect(JSON.parse(localStorage.getItem(PICKS_KEY)!).me).toBe("bundled:burn.txt");
});
