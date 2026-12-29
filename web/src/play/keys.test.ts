import { expect, test } from "vitest";
import { command, isTextField } from "./keys";

const press = (key: string, code: string, extra = {}) => ({ key, code, ...extra });
const board = { typing: false, onButton: false };
const field = (tagName: string, type?: string) => ({ tagName, type }) as unknown as EventTarget;

test("keys do nothing while a text field has the focus", () => {
  expect(isTextField(field("INPUT", "number"))).toBe(true);
  expect(isTextField(field("TEXTAREA"))).toBe(true);
  expect(isTextField(field("INPUT", "checkbox"))).toBe(false);
  const typing = { typing: true, onButton: false };
  expect(command(press("1", "Digit1"), typing)).toBeNull();
  expect(command(press("z", "KeyZ", { ctrlKey: true }), typing)).toBeNull();
  expect(command(press("Escape", "Escape"), typing)).toBeNull();
});

test("Ctrl leaves the numbers to the browser, a held key acts once, a button takes its own Space", () => {
  expect(command(press("1", "Digit1", { ctrlKey: true }), board)).toBeNull();
  expect(command(press("z", "KeyZ", { metaKey: true }), board)).toBe("undo");
  expect(command(press("!", "Digit1"), board)).toBe("main");
  expect(command(press(" ", "Space", { repeat: true }), board)).toBeNull();
  expect(command(press(" ", "Space"), { typing: false, onButton: true })).toBeNull();
  expect(command(press(" ", "Space"), board)).toBe("main");
});
