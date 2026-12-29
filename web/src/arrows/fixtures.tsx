/** Development only: the real game page over a server faked in the page,
 * `?scene=<name>`. `window.scene.show(board, events)` moves the game on. */
import { createRoot } from "react-dom/client";
import { board as saved } from "../board/fixtureData";
import type { CardView } from "../cards/types";
import { rememberSeat } from "../game/seats";
import { GamePage } from "../play/GamePage";
import "../style.css";
import { scenes, type SceneName } from "./scenes";

const query = new URLSearchParams(location.search);
const name = (query.get("scene") ?? "targets") as SceneName;
let current = scenes(saved("crowded").view)[name] ?? scenes(saved("crowded").view).targets;
let version = 0;
let number = 0;
const listeners = new Set<(line: string) => void>();

const json = (body: unknown, headers: Record<string, string> = {}) => new Response(JSON.stringify(body), { headers });

window.fetch = async (input, init) => {
  const url = new URL(String(input), location.href);
  const path = url.pathname;
  if (path.endsWith("/events")) {
    if (url.searchParams.get("follow") === "false") return new Response("");
    return new Response(
      new ReadableStream({
        start(controller) {
          const send = (line: string) => controller.enqueue(new TextEncoder().encode(line));
          listeners.add(send);
          init?.signal?.addEventListener("abort", () => listeners.delete(send));
        },
      }),
    );
  }
  if (path.endsWith("/log")) return json({ log: [], last_seq: 0 });
  if (path.endsWith("/playable")) return json({ playable: {} });
  if (path.includes("/affordances/")) return json((current as { affordance?: object }).affordance);
  if (init?.method === "POST") window.scene.posts.push({ path, body: JSON.parse(String(init.body)) });
  if (path === "/api/games/scene") {
    const tag = `"${version}"`;
    if (new Headers(init?.headers).get("If-None-Match") === tag) return new Response(null, { status: 304 });
    return json(current, { ETag: tag });
  }
  return json({ allowed: true, accepted: true, games: [] });
};

declare global {
  interface Window {
    scene: {
      board(): unknown;
      cards: CardView[];
      posts: { path: string; body: Record<string, unknown> }[];
      show(patch: object, events?: object[]): void;
    };
  }
}

window.scene = {
  posts: [],
  board: () => current,
  cards: saved("crowded").view.battlefield,
  show(patch, events = []) {
    current = { ...current, ...patch };
    version++;
    const lines = events.map((event) => `${JSON.stringify({ number: ++number, ...event })}\n`).join("") || "\n";
    // an event makes the page read the board at once
    const nudge = events.length ? lines : `${JSON.stringify({ number: ++number, type: "step" })}\n`;
    for (const send of listeners) send(nudge);
  },
};

rememberSeat(localStorage, { gameId: "scene", uid: "seat", aiUid: null } as Parameters<typeof rememberSeat>[1]);
createRoot(document.getElementById("root")!).render(<GamePage gameId="scene" />);
