import { expect, test } from "vitest";
import { noticesOf } from "./words";

test("every kind reads, one nobody has heard of too, and repeats are counted", () => {
  const notices = [
    { kind: "brand_new_thing_notices", source_name: "Stock Up", text: "draw two" },
    { kind: "targeting_notices", notice_kind: "no_legal_targets", source_name: "Shock" },
  ];
  const [first, second] = noticesOf([
    { seq: 1, detail: { notices } },
    { seq: 2, detail: { notices: [notices[0]] } },
  ]);
  expect(first).toEqual({ text: expect.stringContaining('Stock Up: the engine hit a gap reading its brand new thing ("draw two")'), times: 2 });
  expect(second.text).toContain("That is the rule, not a bug.");
});
