import { expect, test } from "vitest";
import { pressGuard } from "./press";

test("a press that began before the button changed its meaning is ignored", () => {
  const guard = pressGuard();
  guard.press("pass: To combat");
  expect(guard.accept("pass: Resolve Lightning Strike")).toBe(false);
  // the next press, begun on the new meaning, counts
  guard.press("pass: Resolve Lightning Strike");
  expect(guard.accept("pass: Resolve Lightning Strike")).toBe(true);
  // a click without a press is the keyboard or a script
  expect(guard.accept("attack: No attack")).toBe(true);
});
