// @vitest-environment jsdom
// A frame that is late or fails never empties the board.
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { replay } from "../logic/replay";
import { useReplay } from "./useReplay";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  localStorage.clear();
});

test("the last good board stays while the next frame is late or has failed", async () => {
  vi.useFakeTimers();
  const entries = [1, 2, 3].map((seq) => ({ seq, action: "cast", detail: { player: "me" }, snapshot: {} }));
  const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
  vi.stubGlobal("fetch", (url: string) => {
    if (url.includes("/frames/2")) return Promise.resolve(json({ detail: "down" }, 500));
    if (url.includes("/frames/3")) return new Promise(() => {});
    if (url.includes("/frames/")) return Promise.resolve(json({ turn_number: 1 }));
    return Promise.resolve(json(url.includes("/review") ? { players: ["me", "them"], exact_frames: [1, 2, 3], entries } : { games: [] }));
  });
  let shown!: ReturnType<typeof useReplay>;
  function Page() {
    shown = useReplay("g");
    return null;
  }
  const root = createRoot(document.createElement("div"));
  const wait = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)));
  await act(async () => root.render(<Page />));
  await wait(50);
  await act(async () => shown.act((t, now) => replay.seek(t, 0, now)));
  await wait(500);
  const first = shown.board;
  expect(first).toEqual({ turn_number: 1 });
  for (const index of [1, 2]) {
    await act(async () => shown.act((t, now) => replay.seek(t, index, now)));
    await wait(500);
    expect([shown.board, shown.loading]).toEqual([first, true]);
  }
  await act(async () => root.unmount());
});
