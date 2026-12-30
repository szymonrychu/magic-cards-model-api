import { expect, test } from "vitest";
import type { LogEntry } from "../api/types";
import { buddyFailure, proposalOf } from "./model";
import { placeBubble } from "./place";

const CARD = "0b7c3f0e-1111-4222-8333-444455556666";
const advice = (seq: number, path: string): LogEntry => ({
  seq,
  action: "advice",
  reasoning: "why",
  detail: { player: "you", method: "POST", path, body: { card_id: CARD }, summary: "Do this", based_on_seq: seq - 1 },
});

test("a proposal shows until the board moves, and a pass never does", () => {
  const cast = advice(5, "/api/games/g/actions/cast?uid=x");
  expect(proposalOf([cast], "you", 0)?.cards).toEqual([CARD]);
  expect(proposalOf([cast, { seq: 6, action: "pass_priority" }], "you", 0)).toBeNull();
  expect(proposalOf([cast], "you", 5)).toBeNull();
  expect(proposalOf([advice(5, "/api/games/g/actions/pass-priority")], "you", 0)).toBeNull();
});

test("the bubble stays on the screen and off its card and the main button", () => {
  const bounds = { x: 4, y: 4, w: 394, h: 866 };
  const card = { x: 150, y: 640, w: 80, h: 110 };
  const main = { x: 280, y: 780, w: 110, h: 60 };
  const size = { w: 232, h: 150 };
  const at = placeBubble(card, [main], size, bounds);
  expect(at.tail).toBe("down");
  expect(at.y + size.h).toBeLessThan(card.y);
  expect(at.x).toBeGreaterThanOrEqual(bounds.x);
  expect(at.x + size.w).toBeLessThanOrEqual(bounds.x + bounds.w);
});

test("a buddy that could not start says why until it starts after all", () => {
  const row = (seq: number, note: string, role = "advisor"): LogEntry => ({ seq, action: "ai_seat", detail: { player: "you", role, note } });
  const failed = row(1, "NOT STARTED - no free slot");
  expect(buddyFailure([failed, row(2, "NOT STARTED - other", "seat")], "you")).toBe("no free slot");
  expect(buddyFailure([failed, row(3, "started as an agent session in pool b")], "you")).toBeNull();
});
