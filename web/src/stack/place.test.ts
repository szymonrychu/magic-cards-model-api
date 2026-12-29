import { describe, expect, it } from "vitest";
import { choosePlace, type Room } from "./place";

const card = (left: number, top: number) => ({ left, top, right: left + 60, bottom: top + 80 });
const room = (clear: ReturnType<typeof card>[]): Room => ({ xs: [240, 0], width: 140, top: 100, bottom: 400, clear });
const forms = [
  { form: "full" as const, natural: 220 },
  { form: "short" as const, natural: 120 },
  { form: "head" as const, natural: 44 },
];

describe("where the stack lies", () => {
  it("takes the other side rather than cover a target", () => {
    expect(choosePlace(room([card(260, 150)]), forms)).toMatchObject({ form: "full", x: 0, y: 100 });
  });

  it("shrinks when every side covers one", () => {
    const both = room([card(260, 180), card(20, 180), card(260, 300), card(20, 300)]);
    expect(choosePlace(both, forms)).toMatchObject({ form: "head" });
  });
});
