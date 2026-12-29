/** Saved situations for the arrows, the stack and the motion, built on the
 * crowded board of the board check. */
import type { CardView, GameView } from "../cards/types";

export type SceneName = "targets" | "graveyard" | "counter" | "blocks" | "crowded" | "aim" | "aimhand" | "big";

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

  return {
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
      stack: [strike, spell("s-negate", "Negate", THEM, "Counter target noncreature spell.", [{ ref: { kind: "card", id: "s-strike", name: "Lightning Strike" }, state: { zone: "stack", owner: ME, legal: true } }])],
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
    aim: {
      ...base,
      pending_decision: {
        kind: "choose_targets",
        player: ME,
        generation: 7,
        source: "Glorious Anthem",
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
        source_card_id: view.hands[ME][0].id,
        targets: [find("Typhoid Rats", THEM)].map((c) => ({ id: c.id, name: c.name, kind: "card" })),
      },
    },
    big: { ...base, stack: [strike], next: [strike, verdict] },
  } as unknown as Record<SceneName, GameView & { stack: unknown[]; next?: unknown[] }>;
}
