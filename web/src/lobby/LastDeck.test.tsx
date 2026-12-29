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
  history.replaceState(null, "", "/");
  vi.unstubAllGlobals();
});

async function open(played: string | null, own = false) {
  HTMLDialogElement.prototype.showModal ??= () => {};
  HTMLDialogElement.prototype.close ??= () => {};
  let arrive!: () => void;
  const late = new Promise<void>((done) => (arrive = done));
  const json = (body: unknown) => new Response(JSON.stringify(body));
  const deck = (name: string) => ({ file: `${name}.txt`, name, fingerprint: name });
  let mine = { id: "1", name: "mine", text: "60 Island", fingerprint: "mine-1", valid: true, updated_at: "1" };
  vi.stubGlobal("fetch", async (input: string, init: RequestInit = {}) => {
    const path = new URL(input, "http://localhost").pathname;
    if (path.endsWith("/me/results")) {
      await late;
      return json({ results: played ? [{ deck: { deck: played } }] : [] });
    }
    if (path.endsWith("/me/decks")) return own ? json({ decks: [mine] }) : new Response("{}", { status: 404 });
    if (path.endsWith("/me/decks/1")) {
      if (init.method === "PUT") mine = { ...mine, text: "59 Island", fingerprint: "mine-2", updated_at: "2" };
      return json(mine);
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
  const settle = () => act(async () => void (await new Promise((done) => setTimeout(done))));
  await settle();
  const hero = () => {
    const found = element.querySelector("[data-testid=hero]")!;
    return [found.querySelector("p")!.textContent, found.querySelector("h2")!.textContent];
  };
  const results = async () => {
    await act(async () => arrive());
    await settle();
  };
  /** The button or deck tile whose words start with `label`, the first of them. */
  const press = async (label: string) => {
    const buttons = [...element.querySelectorAll<HTMLElement>("button, a")];
    const found = buttons.find((b) => b.textContent!.startsWith(label))!;
    if (!found) throw new Error(`no ${label} in ${buttons.map((b) => b.textContent).join("|")}`);
    await act(async () => {
      found.dispatchEvent(new Event("pointerdown", { bubbles: true }));
      found.click();
    });
    await settle();
  };
  return { element, hero, results, press, settle };
}

test("with no stored pick the deck of the newest result is shown, once it is known", async () => {
  const page = await open("amulet");
  expect(page.hero()).toEqual(["Your deck", "boros_energy"]);
  await page.results();
  expect(page.hero()).toEqual(["Last played deck", "amulet"]);
  expect(localStorage.getItem(PICKS_KEY)).toBeNull();
});

test("a stored pick stays, and is not called the last played one when it is not", async () => {
  localStorage.setItem(PICKS_KEY, JSON.stringify({ me: "bundled:burn.txt" }));
  const page = await open("amulet");
  await page.results();
  expect(page.hero()).toEqual(["Your deck", "burn"]);
});

test("a pick made before the results arrive is kept", async () => {
  const page = await open("amulet");
  await page.press("burn");
  await page.results();
  await page.press("Home");
  expect(page.hero()).toEqual(["Your deck", "burn"]);
});

test("results that arrive after a touch change nothing", async () => {
  const page = await open("amulet");
  await act(async () => void document.body.dispatchEvent(new Event("pointerdown", { bubbles: true })));
  await page.results();
  expect(page.hero()).toEqual(["Your deck", "boros_energy"]);
});

test("results that arrive with the match setup open change nothing", async () => {
  const page = await open("amulet");
  await act(async () => page.element.querySelector<HTMLButtonElement>("[data-testid=play]")!.click());
  await page.settle();
  await page.results();
  expect(page.hero()).toEqual(["Your deck", "boros_energy"]);
});

test("the shown deck stays when its list is edited and saved", async () => {
  const page = await open("mine-1", true);
  await page.results();
  expect(page.hero()).toEqual(["Last played deck", "mine"]);
  await page.press("View list");
  await page.press("Edit list");
  const list = page.element.querySelector("textarea")!;
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")!.set!.call(list, "59 Island");
    list.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await page.press("Save");
  await page.press("Home");
  expect(page.hero()).toEqual(["Your deck", "mine"]);
});
