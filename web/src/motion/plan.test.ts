import { describe, expect, it } from "vitest";
import { planMotion, type Spot } from "./plan";

const spot = (x: number, extra: Partial<Spot> = {}): Spot => ({ x, y: 100, w: 60, h: 84, turned: false, zone: "my-creatures", ...extra });
const at = (zone: string, owner: string) => ({ zone, owner });

describe("what moved", () => {
  it("a mass wipe sends every token to its owner's graveyard", () => {
    const ids = Array.from({ length: 30 }, (_, i) => `t${i}`);
    const prev = new Map(ids.map((id, i) => [id, spot(i * 10)]));
    const was = new Map(ids.map((id) => [id, at("battlefield", "You")]));
    const now = new Map(ids.map((id) => [id, at("graveyard", "You")]));
    const moves = planMotion(prev, new Map(), was, now, [], "You");
    expect(moves).toHaveLength(30);
    expect(moves.every((m) => m.kind === "fly" && "pile" in m.to && m.to.pile === "graveyard" && !m.theirs)).toBe(true);
  });

  it("takes the origin of a card nobody saw from its event, else from its owner", () => {
    const next = new Map([
      ["a", spot(10)],
      ["b", spot(80)],
    ]);
    const now = new Map([
      ["a", at("battlefield", "Them")],
      ["b", at("battlefield", "Them")],
    ]);
    const events = [{ number: 1, type: "move", card: { id: "b" }, from: { zone: "library", player: "Them" } }];
    const moves = planMotion(new Map(), next, new Map(), now, events, "You");
    expect(moves.map((m) => m.kind === "fly" && "pile" in m.from && m.from.pile)).toEqual(["hand", "library"]);
  });

  it("turns a tapped card in place, and leaves a piled one alone", () => {
    const prev = new Map([
      ["a", spot(10)],
      ["b", spot(80)],
    ]);
    const next = new Map([["a", spot(10, { turned: true })]]);
    const board = new Map([
      ["a", at("battlefield", "You")],
      ["b", at("battlefield", "You")],
    ]);
    expect(planMotion(prev, next, board, board, [], "You").map((m) => [m.kind, m.id])).toEqual([["shift", "a"]]);
  });

  // the stream's first events can already be on the loaded board
  it("moves nothing for events the board already shows", () => {
    const drawn = new Map([["a", spot(10)]]);
    const board = new Map([
      ["a", at("battlefield", "Them")],
      ["piled", at("battlefield", "Them")],
    ]);
    const events = [
      { number: 8, type: "move", card: { id: "a" }, from: { zone: "hand", player: "Them" } },
      { number: 9, type: "created", card: { id: "piled" } },
      { number: 10, type: "damage", card: { id: "a" }, amount: 2 },
    ];
    const next = new Map([...drawn, ["piled", spot(80)]]);
    expect(planMotion(drawn, next, board, board, events, "You")).toEqual([]);
  });
});
