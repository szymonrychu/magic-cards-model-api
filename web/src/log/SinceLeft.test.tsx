// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { SinceLeft } from "./SinceLeft";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  localStorage.clear();
  document.body.innerHTML = "";
});

/** The page left for a minute and come back to, with nothing new read yet. */
async function returned() {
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
  return { element, show, unmount: () => act(async () => root.unmount()) };
}

test("after more than a minute out of sight, what happened is shown", async () => {
  const page = await returned();
  await page.show(2);
  expect(page.element.textContent).toContain("line 2");
  await page.unmount();
});

test("what follows our own press after a return is not news", async () => {
  const page = await returned();
  await act(async () => void dispatchEvent(new Event("pointerdown")));
  await page.show(2);
  expect(page.element.textContent).toBe("");
  await page.unmount();
});

test("Esc closes the box and reaches nothing under it", async () => {
  const under = vi.fn();
  addEventListener("keydown", under);
  const page = await returned();
  await page.show(2);
  await act(async () => void dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })));
  expect(page.element.textContent).toBe("");
  expect(under).not.toHaveBeenCalled();
  removeEventListener("keydown", under);
  await page.unmount();
});
