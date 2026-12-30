import { expect, test } from "vitest";
import source from "../public/sw.js?raw";

const ORIGIN = "https://play.test";
const keyFor = new Function("self", `${source}; return keyFor;`)({
  location: { origin: ORIGIN },
  addEventListener: () => {},
}) as (url: string) => string | null;

test("the worker stores the page and static files, never the api, login or a seat query", () => {
  const game = `/${"0".repeat(32)}`;
  for (const path of ["/", `${game}/`, `${game}/replay`, `${game}/match`, "/history/statistics"]) {
    expect(keyFor(ORIGIN + path), path).toBe(`${ORIGIN}/`);
  }
  expect(keyFor(`${ORIGIN}${game}/manifest.webmanifest`)).toBe(`${ORIGIN}/manifest.webmanifest`);
  expect(keyFor(`${ORIGIN}/assets/index-a_B-1.js`)).toBe(`${ORIGIN}/assets/index-a_B-1.js`);
  for (const path of ["/api/decks", `${game}/api/x`, "/config.json", "/oauth2/sign_in", `${game}/?seat=abc`]) {
    expect(keyFor(ORIGIN + path), path).toBeNull();
  }
});

test("the worker stores neither a redirect nor the login page a redirect led to", async () => {
  const stored: string[] = [];
  const caches = { open: async () => ({ put: async (key: string) => void stored.push(key), keys: async () => [] }) };
  const self = { location: { origin: ORIGIN }, addEventListener: () => {} };
  const keep = new Function("self", "caches", `${source}; return keep;`)(self, caches) as (key: string, response: unknown) => Promise<boolean>;
  const answer = (extra: object) => ({
    status: 200,
    redirected: false,
    type: "basic",
    headers: new Headers({ "Content-Type": "text/html" }),
    clone: () => ({ text: async () => "" }),
    ...extra,
  });
  for (const bad of [answer({ redirected: true }), answer({ status: 0, type: "opaqueredirect" }), answer({ status: 401 })]) {
    expect(await keep(`${ORIGIN}/`, bad)).toBe(false);
  }
  expect(await keep(`${ORIGIN}/assets/a.js`, answer({}))).toBe(false);
  expect(stored).toEqual([]);
  expect(await keep(`${ORIGIN}/`, answer({}))).toBe(true);
});
