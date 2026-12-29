import { expect, test } from "vitest";
import { handTap, hold, move, press, release } from "./gesture";

test("a tap, a long press and a push up never turn into each other", () => {
  const start = press(100, 500, true);
  // a wobble inside the slop is still a tap, and still becomes a long press
  const wobbled = move(start, 106, 494);
  expect(release(wobbled, 494)).toBe("tap");
  // held: the release does nothing, however far the finger then goes
  const held = hold(wobbled);
  expect(release(move(held, 100, 300), 300)).toBe("none");
  // pushed up: plays, and the hold timer that fires late shows nothing
  const pushed = hold(move(start, 100, 440));
  expect(pushed.held).toBe(false);
  expect(release(pushed, 440)).toBe("play");
  // dragged out and back again, or sideways: neither a tap nor a play
  expect(release(move(start, 100, 440), 498)).toBe("none");
  expect(release(move(start, 160, 500), 500)).toBe("none");
  // only a hand card is pushed
  expect(release(move(press(100, 500, false), 100, 400), 400)).toBe("none");
});

test("a finger raises a hand card first; a mouse and a script play at once", () => {
  expect(handTap("touch", null, "a")).toBe("raise");
  expect(handTap("touch", "b", "a")).toBe("raise");
  expect(handTap("touch", "a", "a")).toBe("play");
  expect(handTap("mouse", null, "a")).toBe("play");
  expect(handTap(null, null, "a")).toBe("play");
});
