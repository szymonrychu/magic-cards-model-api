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
