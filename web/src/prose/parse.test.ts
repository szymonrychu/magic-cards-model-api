import { expect, test } from "vitest";
import { blocks } from "./parse";

const b = (text: string) => ({ tag: "b", children: [text] });

test("a review's headings, paragraphs and bullets", () => {
  const text = "**What decided it.** Karn did.\n\n## What went well\n\n- **Turn 1:** a mulligan\n  to six.\n- Turn 4.\n1. first";
  expect(blocks(text)).toEqual([
    { tag: "p", children: [b("What decided it."), " Karn did."] },
    { tag: "h", children: ["What went well"] },
    { tag: "ul", start: 1, items: [[b("Turn 1:"), " a mulligan to six."], ["Turn 4."]] },
    { tag: "ol", start: 1, items: [["first"]] },
  ]);
});

test("what is not markdown stays as written", () => {
  const text = "an **unclosed pair, a lone * and 2 * 3 * 4,\nplay_land and __init__";
  expect(blocks(text)).toEqual([{ tag: "p", children: [text] }]);
});
