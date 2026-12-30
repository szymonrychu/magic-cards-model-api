// What a tap on a card means: in the hand, on the battlefield and on a mana source.
import { expect, test } from "vitest";
import { planHandCard, planPermanent, planPin } from "./plans";

const spell = { id: "c", name: "Bolt", type_line: "Instant" };
const forest = { id: "c", name: "Forest", type_line: "Basic Land" };
const mdfc = { id: "c", name: "Sea Gate", type_line: "Sorcery // Land", faces: [{ type_line: "Sorcery" }, { name: "Sea Gate, Reborn", land_face: true }] };

test.each([
  ["a spell", spell, null, { kind: "cast" }],
  ["a land", forest, null, { kind: "land" }],
  ["a spell with a land back", mdfc, null, { kind: "menu", isLand: false, landFace: "Sea Gate, Reborn" }],
  ["a card that cycles", { ...spell, special_actions: { cycling: [{}] } }, null, { kind: "menu", cycling: [{}] }],
  ["a card that can be foretold", { ...spell, special_actions: { foretell: {} } }, null, { kind: "menu", specials: ["foretell"] }],
  ["the card being cast", spell, { cardId: "c" }, { kind: "cancel" }],
  ["another card while aiming", spell, { cardId: "x" }, { kind: "target", id: "c" }],
])("a tap in the hand: %s", (_, card, action, plan) => {
  expect(planHandCard(card as never, action as never)).toMatchObject(plan);
});

const tap = { index: 0, is_mana_ability: true, cost: "{T}" };
const draw = { index: 1, is_mana_ability: false, cost: "{2}, {T}" };
const mine = (extra: object = {}) => ({ id: "c", name: "Thing", controller: "me", type_line: "Artifact", abilities: [], ...extra });
const theirs = mine({ controller: "them" });
const asked = (kind: string, player = "me") => ({ kind, player });
const boardOf = (active: string, pending: object | null) => ({ you: "me", players: [{ username: "me" }, { username: "them" }], active_player: active, priority_holder: "me", pending_decision: pending });
// CR 723: we make their choices, and they hold the priority
const controlling = (pending: object | null) => ({ ...boardOf("them", pending), players: [{ username: "me" }, { username: "them", decisions_made_by: "me" }], priority_holder: "them" });

test.each([
  ["a source while paying a question", mine({ abilities: [tap] }), null, "me", asked("pay_mana"), { kind: "pin_decision" }],
  ["a source while casting", mine({ abilities: [tap] }), { cardId: "x", kind: "cast" }, "me", null, { kind: "pin" }],
  ["a source that is also a target", mine({ abilities: [tap] }), { cardId: "x", kind: "cast", affordance: { candidates: [{ id: "c" }] } }, "me", null, { kind: "target" }],
  ["a card while targets are asked", theirs, null, "them", asked("choose_targets"), { kind: "target" }],
  ["my creature when attackers are asked", mine(), null, "me", asked("declare_attackers"), { kind: "attack" }],
  ["a creature when blockers are asked", mine(), null, "them", asked("declare_blockers"), { kind: "block" }],
  ["a blocker after the declaration", mine({ abilities: [draw] }), null, "them", null, { kind: "activate", abilityIndex: 0 }],
  ["their permanent", theirs, null, "me", null, { kind: "none" }],
  ["nothing to activate", mine(), null, "me", null, { kind: "none", reason: "Thing has no activated abilities" }],
  ["two abilities", mine({ abilities: [tap, draw] }), null, "me", null, { kind: "menu" }],
  ["a vehicle", mine({ type_line: "Artifact - Vehicle", oracle_text: "Crew 2" }), null, "me", null, { kind: "menu", vehicle: true }],
  ["equipment", mine({ type_line: "Artifact - Equipment" }), null, "me", null, { kind: "menu", equipment: true }],
  ["a room", mine({ type_line: "Enchantment - Room" }), null, "me", null, { kind: "menu", room: true }],
  ["a station", mine({ keywords: ["Station"] }), null, "me", null, { kind: "menu", station: true }],
])("a tap on the battlefield: %s", (_, card, action, active, pending, plan) => {
  expect(planPermanent(card as never, action as never, boardOf(active, pending) as never)).toMatchObject(plan);
});

test.each([
  ["a source while paying their question", [tap], null, asked("pay_mana", "them"), { kind: "pin_decision" }],
  ["a source while casting for them", [tap], { cardId: "x", kind: "cast" }, null, { kind: "pin" }],
  ["their ability", [draw], null, null, { kind: "activate", abilityIndex: 0 }],
])("a tap on a controlled player's permanent: %s", (_, abilities, action, pending, plan) => {
  expect(planPermanent(mine({ controller: "them", abilities }) as never, action as never, controlling(pending) as never)).toMatchObject(plan);
});

const dual = { index: 0, is_mana_ability: true, cost: "{T}", mana_options: ["U", "R"] };

test.each([
  ["a basic land", [{ ...tap, mana_options: ["G"] }], [], { kind: "pin", abilityIndex: null, color: "G" }],
  ["a pinned source again", [tap], [{ card_id: "c" }], { kind: "unpin" }],
  ["two mana abilities", [tap, { ...tap, index: 1 }], [], { kind: "ability" }],
  ["a choice of colour", [dual], [], { kind: "colour", colors: ["U", "R"] }],
  ["a cost beyond the tap", [{ ...tap, cost: "{T}, Pay 1 life", mana_options: ["B"] }], [], { kind: "pin", abilityIndex: 0, color: "B" }],
])("a mana source while paying: %s", (_, abilities, pinned, plan) => {
  expect(planPin(mine({ abilities }) as never, pinned as never)).toMatchObject(plan);
});
