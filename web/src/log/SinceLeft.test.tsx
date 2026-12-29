// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, test, vi } from "vitest";
import { SinceLeft } from "./SinceLeft";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

test("after more than a minute out of sight, what happened is shown", async () => {
  vi.useFakeTimers();
  let seen = "visible";
  vi.spyOn(document, "visibilityState", "get").mockImplementation(() => seen as DocumentVisibilityState);
  const element = document.body.appendChild(document.createElement("div"));
  const root = createRoot(element);
  const line = (seq: number) => ({ seq, parts: [`line ${seq}`], reason: "", quiet: false });
  const show = (lastSeq: number) =>
    act(async () => root.render(<SinceLeft gameId="g" lines={[line(1), line(lastSeq)]} lastSeq={lastSeq} show={() => {}} openLog={() => {}} />));
  const turn = (to: string) => act(async () => void ((seen = to), document.dispatchEvent(new Event("visibilitychange"))));
  await show(1);
  await turn("hidden");
  vi.advanceTimersByTime(61_000);
  await turn("visible");
  await show(2);
  expect(element.textContent).toContain("line 2");
  vi.useRealTimers();
});
