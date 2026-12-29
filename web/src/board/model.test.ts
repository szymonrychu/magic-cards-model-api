import { describe, expect, it } from "vitest";
import { chips, fitting } from "../cards/describe";
import type { CardView, GameView, PlayerView } from "../cards/types";
import { boardModel } from "./model";

let next = 0;
const card = (name: string, extra: Partial<CardView> = {}): CardView => ({
  id: `c${next++}`,
  name,
  card_name: name,
  zone: "battlefield",
  controller: "me",
  tapped: false,
  face_up: true,
  type_line: "Creature",
  ...extra,
});

const seat = (username: string): PlayerView => ({
  username,
  life: 20,
  counters: {},
  mana_pool: { floating: {} },
  hand_count: 0,
  library_count: 0,
  graveyard_count: 0,
});

const view = (battlefield: CardView[], extra: Partial<GameView> = {}): GameView => ({
  you: "me",
  players: [seat("me"), seat("them")],
  battlefield,
  exile: [],
  hands: {},
  step: "declare_blockers",
  active_player: "me",
  ...extra,
});

describe("board model", () => {
  it("piles equal cards from the form's threshold", () => {
    const battlefield = [card("Saproling"), card("Saproling"), card("Saproling")];
    const sizes = (threshold: number) => boardModel(view(battlefield), { threshold }).rows.myCreatures.map((e) => e.ids.length);
    expect(sizes(2)).toEqual([3]);
    expect(sizes(4)).toEqual([1, 1, 1]);
  });

  it("keeps targets, attackers, blockers and face-down cards out of piles", () => {
    const [target, attacker, blocker, a, b] = Array.from({ length: 5 }, () => card("Saproling"));
    const hidden = [card("face down", { face_up: false }), card("face down", { face_up: false })];
    const combat = { attacks: [{ attacker: attacker.id, defender: "them", blockers: [blocker.id] }] };
    const row = boardModel(view([target, attacker, blocker, a, b, ...hidden], { combat }), {
      threshold: 2,
      opened: [target.id],
    }).rows.myCreatures;
    expect(row.map((e) => e.ids)).toEqual([[target.id], [attacker.id], [blocker.id], [a.id, b.id], [hidden[0].id], [hidden[1].id]]);
    expect(row.filter((e) => e.open).map((e) => e.card.id)).toEqual([target.id, attacker.id, blocker.id]);
  });

  it("gives a tucked card its own flags and a phased card its old place", () => {
    const [a, b, c] = [card("A"), card("B"), card("C")];
    const sword = card("Sword", { type_line: "Artifact Equipment", attached_to: { kind: "card", id: b.id, name: "B" } });
    const row = boardModel(view([a, c], { phased_out: [b, sword] }), { threshold: 4, order: [a.id, b.id, c.id], playable: { [sword.id]: ["activate"] } })
      .rows.myCreatures;
    expect(row.map((e) => e.card.name)).toEqual(["A", "B", "C"]);
    expect(row[1].under[0].flags).toMatchObject({ phased: true, playable: true });
  });
});

describe("chips", () => {
  const battleworn = card("a face-down card", {
    card_name: null,
    face_up: false,
    counters: { "+1/+1": 2 },
    summoning_sick: true,
    status: { suspected: true },
  });

  it("says the public facts of a face-down card", () => {
    expect(chips(battleworn).map((chip) => chip.text)).toEqual(["Sick", "+1/+1 x2", "Suspected"]);
  });

  it("counts the chips that do not fit", () => {
    expect(fitting(chips(battleworn), 2).map((chip) => chip.text)).toEqual(["Sick", "+2"]);
    expect(fitting(chips(battleworn), 3)).toHaveLength(3);
  });
});
