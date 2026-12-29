import { describe, expect, it } from "vitest";
import type { Board } from "../api/types";
import { emptyState } from "../game/store";
import { arrowSpecs } from "./specs";

const spell = (id: string, controller: string, refs: [string, string][], states: object[]) => ({
  id,
  controller,
  target_refs: refs.map(([kind, ref]) => ({ kind, id: ref, name: ref })),
  target_states: states,
});

const board = (extra: object) =>
  ({
    you: "You",
    players: [{ username: "You" }, { username: "Them" }],
    stack: [],
    battlefield: [],
    exile: [],
    graveyards: {},
    combat: { attacks: [] },
    ...extra,
  }) as unknown as Board;

describe("arrows", () => {
  it("points at where each target is, greys an illegal one and never at a hidden zone", () => {
    const specs = arrowSpecs(
      board({
        stack: [
          spell(
            "s1",
            "Them",
            [
              ["player", "You"],
              ["card", "dead"],
              ["card", "bounced"],
            ],
            [
              { zone: null, owner: null, legal: true },
              { zone: "graveyard", owner: "You", legal: false },
              { zone: null, owner: null, legal: false },
            ],
          ),
        ],
      }),
      emptyState(),
    );
    expect(specs).toEqual([
      { from: { stack: "s1" }, to: { player: "You" }, kind: "theirs", broken: false },
      { from: { stack: "s1" }, to: { pile: "graveyard", player: "You" }, kind: "theirs", broken: true },
    ]);
  });

  it("draws blocks, and an attack only when it is not at a player", () => {
    const specs = arrowSpecs(
      board({
        combat: {
          attacks: [
            { attacker: "a1", defender: "Them", blockers: ["b1", "b2"] },
            { attacker: "a2", defender: "walker", blockers: [] },
          ],
        },
      }),
      emptyState(),
    );
    expect(specs.map((s) => s.kind)).toEqual(["block", "block", "attack"]);
  });
});
