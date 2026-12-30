// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, test, vi } from "vitest";
import { Card, KnownCard } from "./Card";
import type { CardView } from "./types";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

afterEach(() => vi.useRealTimers());

test("a picture that failed is asked for again a few times, and when the network returns", async () => {
  vi.useFakeTimers();
  const element = document.body.appendChild(document.createElement("div"));
  const root = createRoot(element);
  const card = { id: "1", name: "Primeval Titan", face_up: true, art_crop: "/api/card-art?name=Primeval+Titan&size=art_crop" } as CardView;
  await act(async () => root.render(<KnownCard card={card} width={48} height={56} />));
  const img = () => element.querySelector("img");
  const fail = () => act(async () => void img()!.dispatchEvent(new Event("error")));
  for (const wait of [1000, 4000, 15000]) {
    await fail();
    expect(img()).toBeNull();
    await act(async () => vi.advanceTimersByTime(wait));
    expect(img()).not.toBeNull();
  }
  await fail();
  await act(async () => vi.advanceTimersByTime(600000));
  expect(img()).toBeNull();
  await act(async () => void window.dispatchEvent(new Event("online")));
  expect(img()).not.toBeNull();
  await act(async () => root.unmount());
});

test("a picture in sight stays while a better one is asked for again", async () => {
  vi.useFakeTimers();
  const element = document.body.appendChild(document.createElement("div"));
  const root = createRoot(element);
  const card = { id: "2", name: "Forest", face_up: true, image: "/api/card-art?name=Forest&size=normal" } as CardView;
  await act(async () => root.render(<Card card={card} width={200} height={280} face="whole" size="large" />));
  const sizes = () => [...element.querySelectorAll("img")].map((img) => img.src.split("size=")[1]);
  await act(async () => void element.querySelector("img")!.dispatchEvent(new Event("error")));
  await act(async () => void element.querySelector("img")!.dispatchEvent(new Event("load")));
  await act(async () => vi.advanceTimersByTime(1000));
  expect(sizes()).toEqual(["normal", "large"]);
  await act(async () => root.unmount());
});
