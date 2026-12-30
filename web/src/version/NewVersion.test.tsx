// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, test, vi } from "vitest";
import { NewVersion } from "./NewVersion";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

async function hint(page: string, server: string) {
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ status: "ok", build_id: server })));
  const element = document.createElement("div");
  const root = createRoot(element);
  await act(async () => root.render(<NewVersion buildId={page} />));
  await act(async () => void (await new Promise((done) => setTimeout(done))));
  const text = element.textContent;
  await act(async () => root.unmount());
  vi.unstubAllGlobals();
  return text;
}

test("the hint appears only for a different real build id", async () => {
  expect(await hint("aaaa1111", "bbbb2222")).toContain("New version");
  expect(await hint("aaaa1111", "aaaa1111")).toBe("");
  expect(await hint("dev", "bbbb2222")).toBe("");
});

test("put away, the hint stays away for that version only", async () => {
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ build_id: "bbbb2222" })));
  const element = document.createElement("div");
  const root = createRoot(element);
  await act(async () => root.render(<NewVersion buildId="aaaa1111" />));
  await act(async () => void (await new Promise((done) => setTimeout(done))));
  await act(async () => element.querySelector<HTMLButtonElement>('[aria-label="Not now"]')!.click());
  await act(async () => root.unmount());
  expect(await hint("aaaa1111", "bbbb2222")).toBe("");
  expect(await hint("aaaa1111", "cccc3333")).toContain("New version");
});
