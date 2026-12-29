// @vitest-environment jsdom
import { expect, test, vi } from "vitest";
import { pollingSource, POLL_MS, READ_MS, type BoardSink } from "./source";

test("a read that never answers does not stop the polling, and coming back reads at once", async () => {
  vi.useFakeTimers();
  let boards = 0;
  vi.stubGlobal("fetch", (url: string, init: RequestInit) => {
    if (url.includes("include=events")) boards++;
    return new Promise((_, fail) => init.signal!.addEventListener("abort", () => fail(init.signal!.reason)));
  });
  const sink = { ticket: () => ({ seq: 1, mutations: 0 }), since: () => 0, connection() {} } as unknown as BoardSink;
  const source = pollingSource("g", "u")(sink);
  source.start();
  await vi.advanceTimersByTimeAsync(READ_MS + POLL_MS);
  expect(boards).toBe(2);
  dispatchEvent(new Event("online"));
  document.dispatchEvent(new Event("visibilitychange"));
  expect(boards).toBe(4);
  source.stop();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});
