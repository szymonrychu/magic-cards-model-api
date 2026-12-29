/** Saved situations for the arrows, the stack and the motion, built on the
 * crowded board of the board check. */
import type { CardView, GameView } from "../cards/types";

export type SceneName = "targets" | "graveyard" | "counter" | "blocks" | "crowded" | "walker" | "aim" | "aimhand" | "big" | "players" | "asked" | "cast";

const ME = "You";
const THEM = "Them";

export function scenes(view: GameView) {
  const find = (name: string, owner: string, at = 0): CardView => view.battlefield.filter((c) => c.name === name && c.controller === owner)[at];
  const art = (name: string) => ({ image: `/api/card-art?name=${encodeURIComponent(name)}&size=normal`, art_crop: `/api/card-art?name=${encodeURIComponent(name)}&size=art_crop` });
  const to = (card: CardView, legal = true) => ({ ref: { kind: "card", id: card.id, name: card.name }, state: { zone: card.zone, owner: card.owner, legal } });
  const player = (username: string) => ({ ref: { kind: "player", id: username, name: username }, state: { zone: null, owner: null, legal: true } });
  const spell = (id: string, name: string, controller: string, text: string, targets: ReturnType<typeof to | typeof player>[], extra: object = {}) => ({
    id,
    kind: "spell",
    type_line: "Instant",
    mana_cost: "{1}{R}",
    name,
    controller,
    owner: controller,
    zone: "stack",
    face_up: true,
    tapped: false,
    oracle_text: text,
    target_refs: targets.map((t) => t.ref),
    target_states: targets.map((t) => t.state),
    ...art(name),
    ...extra,
  });
  const dead: CardView = { ...find("Grizzly Bears", ME), id: "dead", name: "Ember Recall", card_name: "Ember Recall", zone: "graveyard" };
  const base = {
    ...view,
    game_id: "scene",
    phase: "main",
    priority_holder: ME,
    turn_number: 5,
    stack: [],
    command: [],
    graveyards: { [ME]: [dead], [THEM]: [] },
    play_permissions: {},
    undo: {},
    combat: { attacks: [] },
  };
  const strike = spell("s-strike", "Lightning Strike", ME, "Lightning Strike deals 3 damage to any target.", [to(find("Wind Drake", THEM))]);
  const verdict = spell("s-verdict", "Night Verdict", THEM, "Destroy target creature.", [to(find("Serra Angel", ME))]);

  const blocks = (pairs: [CardView, CardView[]][]) =>
    pairs.map(([attacker, blockers]) => ({ attacker: attacker.id, defender: ME, blockers: blockers.map((b) => b.id) }));
  const three = blocks([
    [find("Air Elemental", THEM), [find("Serra Angel", ME), find("Grizzly Bears", ME)]],
    [find("Frost Titan", THEM), [find("Shivan Dragon", ME)]],
  ]);

  // the first card of the hand, as a spell that wants a target
  const bolt = {
    ...view.hands[ME][0],
    cast: { mana_cost: "{1}{R}", needs_x: false, targeting: { targets_anything: true, understood: true, minimum: 1, maximum: 1, requirements: [] } },
  } as unknown as CardView;
  const gone = (owner: string, zone: "graveyard" | "exile", id: string): CardView => ({ ...dead, id, owner, controller: owner, zone });

  return {
    // one spell pointing at both players, both graveyards and both exiles
    players: {
      ...base,
      graveyards: { [ME]: [dead], [THEM]: [gone(THEM, "graveyard", "their-dead")] },
      exile: [gone(ME, "exile", "my-gone"), gone(THEM, "exile", "their-gone")],
      stack: [
        spell("s-all", "Reckoning", ME, "Reckoning points everywhere.", [
          player(THEM),
          player(ME),
          to(gone(THEM, "graveyard", "their-dead")),
          to(dead),
          to(gone(THEM, "exile", "their-gone")),
          to(gone(ME, "exile", "my-gone")),
        ]),
      ],
    },
    // a question while something is on the stack
    asked: {
      ...base,
      stack: [verdict, strike],
      pending_decision: {
        kind: "choose_targets",
        player: ME,
        generation: 9,
        source: "Glorious Anthem",
        prompt: "a creature",
        target_minimum: 1,
        target_maximum: 1,
        source_card_id: find("Glorious Anthem", ME).id,
        targets: [find("Wind Drake", THEM), find("Typhoid Rats", THEM)].map((c) => ({ id: c.id, name: c.name, kind: "card" })),
      },
    },
    cast: {
      ...base,
      stack: [verdict],
      hands: { [ME]: [bolt, ...view.hands[ME].slice(1)] },
      affordance: {
        targets_anything: true,
        understood: true,
        requirements: [{ phrase: "any target", count: 1, minimum: 1, mode: null }],
        candidates: [find("Typhoid Rats", THEM), find("Wind Drake", THEM), find("Sengir Vampire", THEM)].map((c) => ({ id: c.id, name: c.name, kind: "card", requirements: [0] })),
      },
    },
    targets: {
      ...base,
      stack: [spell("s-twin", "Twin Sparks", ME, "1 damage to each of up to two targets.", [to(find("Hypnotic Specter", THEM)), player(THEM)])],
    },
    graveyard: {
      ...base,
      stack: [spell("s-snare", "Grave Snare", THEM, "Exile target card from a graveyard.", [to(dead)])],
    },
    counter: {
      ...base,
      stack: [spell("s-negate", "Negate", THEM, "Counter target noncreature spell.", [{ ref: { kind: "card", id: "s-strike", name: "Lightning Strike" }, state: { zone: "stack", owner: ME, legal: true } }]), strike],
    },
    blocks: { ...base, step: "declare_blockers", active_player: THEM, combat: { attacks: three } },
    // ten arrows: five spell targets, four blocks and one attack on a planeswalker
    crowded: {
      ...base,
      step: "declare_blockers",
      active_player: THEM,
      stack: [
        spell("s-twin", "Twin Sparks", ME, "1 damage to each of three targets.", [to(find("Typhoid Rats", THEM)), to(find("Jace Beleren", THEM)), player(THEM)]),
        spell("s-snare", "Grave Snare", THEM, "Exile target card from a graveyard.", [to(dead)]),
        spell("s-arc", "Lava Arc", ME, "4 damage to any target.", [to(find("Sengir Vampire", THEM), false)]),
      ],
      combat: {
        attacks: [
          ...blocks([
            [find("Air Elemental", THEM), [find("Serra Angel", ME), find("Grizzly Bears", ME)]],
            [find("Frost Titan", THEM), [find("Shivan Dragon", ME), find("White Knight", ME)]],
          ]),
          { attacker: find("Llanowar Elves", ME).id, defender: find("Jace Beleren", THEM).id, blockers: [] },
        ],
      },
    },
    // our planeswalker aims steeply up at a tapped land of theirs
    walker: {
      ...base,
      // fourth of ours, so that it stands under the phase bar
      battlefield: [...view.battlefield.slice(0, 3), { ...find("Jace Beleren", THEM), id: "karn", name: "Karn, the Great Creator", card_name: "Karn, the Great Creator", controller: ME, owner: ME }, ...view.battlefield.slice(3)],
      pending_decision: {
        kind: "choose_targets",
        player: ME,
        generation: 10,
        source: "Karn, the Great Creator",
        prompt: "a land",
        target_minimum: 1,
        target_maximum: 1,
        source_card_id: "karn",
        targets: [find("Island", THEM, 0)].map((c) => ({ id: c.id, name: c.name, kind: "card" })),
      },
    },
    aim: {
      ...base,
      pending_decision: {
        kind: "choose_targets",
        player: ME,
        generation: 7,
        source: "Glorious Anthem",
        prompt: "a creature",
        target_minimum: 1,
        target_maximum: 1,
        source_card_id: find("Glorious Anthem", ME).id,
        targets: [find("Wind Drake", THEM), find("Typhoid Rats", THEM), find("Hypnotic Specter", THEM)].map((c) => ({ id: c.id, name: c.name, kind: "card" })),
      },
    },
    // from a card in the hand, which a lying phone shows by half
    aimhand: {
      ...base,
      pending_decision: {
        kind: "choose_targets",
        player: ME,
        generation: 8,
        source: "Lightning Strike",
        prompt: "a creature",
        target_minimum: 1,
        target_maximum: 1,
        source_card_id: view.hands[ME][0].id,
        targets: [find("Typhoid Rats", THEM)].map((c) => ({ id: c.id, name: c.name, kind: "card" })),
      },
    },
    big: { ...base, stack: [strike], next: [verdict, strike] },
  } as unknown as Record<SceneName, GameView & { stack: unknown[]; next?: unknown[] }>;
}
