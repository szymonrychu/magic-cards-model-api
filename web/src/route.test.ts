import { expect, test } from "vitest";
import { gameIdFromPath } from "./route";

test("reads the game id from a game page address only", () => {
  const id = "0123456789abcdef".repeat(2);
  expect(gameIdFromPath(`/${id}/`)).toBe(id);
  expect(gameIdFromPath(`/${id}`)).toBe(id);
  expect(gameIdFromPath("/")).toBeNull();
  expect(gameIdFromPath(`/${id}0/`)).toBeNull();
});
