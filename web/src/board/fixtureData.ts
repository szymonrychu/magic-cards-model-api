/** Saved boards for the development page and the browser check. */
import type { CardView, GameView, PlayerView, PermanentStatus } from "../cards/types";

export const BOARDS = ["early", "normal", "crowded", "states", "combat", "known3", "known7"] as const;
export type BoardName = (typeof BOARDS)[number];

let next = 0;

type Extra = Partial<CardView> & { status?: PermanentStatus };

function card(name: string, type: string, owner: string, extra: Extra = {}): CardView {
  const art = `/api/card-art?name=${encodeURIComponent(name)}`;
  return {
    id: `c${next++}`,
    name,
    card_name: name,
    zone: "battlefield",
    controller: owner,
    owner,
    tapped: false,
    face_up: true,
    type_line: type,
    image: `${art}&size=normal`,
    art_crop: `${art}&size=art_crop`,
    ...extra,
  };
}

const creature = (name: string, owner: string, power: number, toughness: number, extra: Extra = {}) =>
  card(name, "Creature", owner, { power, toughness, printed_power: power, printed_toughness: toughness, ...extra });

function lands(owner: string, list: [string, number, number][]): CardView[] {
  return list.flatMap(([name, count, tapped]) =>
    Array.from({ length: count }, (_, i) => card(name, "Land", owner, { tapped: i < tapped })),
  );
}

function player(username: string, extra: Partial<PlayerView> = {}): PlayerView {
  return {
    username,
    life: 20,
    counters: {},
    mana_pool: { floating: {} },
    hand_count: 7,
    library_count: 40,
    graveyard_count: 0,
    ...extra,
  };
}

const ME = "You";
const THEM = "Them";

const HAND = () =>
  [
    ["Lightning Strike", "Instant"],
    ["Serra Angel", "Creature"],
    ["Mountain", "Basic Land"],
    ["Air Elemental", "Creature"],
    ["Pacifism", "Enchantment"],
    ["Divination", "Sorcery"],
    ["Giant Growth", "Instant"],
  ].map(([name, type]) =>
    card(name, type, ME, { zone: "hand", ...(type === "Creature" && { power: 4, toughness: 4, printed_power: 4, printed_toughness: 4 }) }),
  );

function game(mine: CardView[], theirs: CardView[], hand: CardView[], extra: Partial<GameView> = {}): GameView {
  return {
    you: ME,
    players: [
      player(ME, { life: 14, hand_count: hand.length, library_count: 41, graveyard_count: 9 }),
      player(THEM, { life: 9, hand_count: 6, library_count: 38, graveyard_count: 11 }),
    ],
    battlefield: [...mine, ...theirs],
    exile: [],
    hands: { [ME]: hand },
    step: "precombat_main",
    active_player: ME,
    ...extra,
  };
}

function crowdedMine(): CardView[] {
  return [
    creature("Grizzly Bears", ME, 2, 2),
    creature("Serra Angel", ME, 4, 4),
    creature("Llanowar Elves", ME, 1, 1, { tapped: true }),
    creature("Shivan Dragon", ME, 5, 5),
    creature("White Knight", ME, 2, 2),
    creature("Giant Spider", ME, 2, 4, { tapped: true }),
    card("Sol Ring", "Artifact", ME, { tapped: true }),
    card("Glorious Anthem", "Enchantment", ME),
    ...lands(ME, [["Plains", 5, 2], ["Mountain", 4, 1], ["Forest", 2, 0], ["Temple Garden", 1, 0]]),
  ];
}

function crowdedTheirs(): CardView[] {
  return [
    creature("Air Elemental", THEM, 4, 4),
    creature("Sengir Vampire", THEM, 4, 4),
    creature("Typhoid Rats", THEM, 1, 1),
    creature("Wind Drake", THEM, 2, 2, { tapped: true }),
    creature("Hypnotic Specter", THEM, 2, 2),
    creature("Frost Titan", THEM, 6, 6),
    card("Howling Mine", "Artifact", THEM),
    card("Jace Beleren", "Legendary Planeswalker", THEM, { counters: { loyalty: 3 } }),
    ...lands(THEM, [["Island", 6, 3], ["Swamp", 4, 1], ["Watery Grave", 1, 0], ["Drowned Catacomb", 1, 0]]),
  ];
}

function states(): GameView {
  const bear = creature("Grizzly Bears", ME, 4, 4, {
    printed_power: 2,
    printed_toughness: 2,
    counters: { "+1/+1": 2 },
    damage: 1,
    summoning_sick: true,
  });
  const aura = card("Pacifism", "Enchantment Aura", THEM, { attached_to: { kind: "card", id: bear.id, name: bear.name } });
  const sword = card("Short Sword", "Artifact Equipment", ME, { attached_to: { kind: "card", id: bear.id, name: bear.name } });
  const ring = card("Oblivion Ring", "Enchantment", ME, { choice: { kind: "color", value: "Blue" } });
  const exiled = card("Serra Angel", "Creature", THEM, { zone: "exile", exile_pile: { linked_permanent_id: ring.id } });
  const mine = [
    bear,
    aura,
    sword,
    ring,
    creature("Hill Giant", ME, 2, 2, { printed_power: 3, printed_toughness: 3, counters: { "-1/-1": 1 }, status: { goaded_by: [THEM], exerted: true } }),
    creature("Llanowar Elves", ME, 1, 1, { tapped: true, status: { monstrous: true, saddled: true, suspected: true }, prepared: true }),
    card("Cat", "Token Creature Cat", ME, { power: 2, toughness: 2, image: null, art_crop: null, status: { token: true, is_copy: true } }),
    card("Ajani Goldmane", "Legendary Planeswalker", ME, { counters: { loyalty: 4 }, status: { loyalty_used: true } }),
    card("Wizard Class", "Enchantment Class", ME, { status: { class_level: 2 } }),
    card("Bottomless Pool", "Enchantment Room", ME, { status: { unlocked_doors: ["Locker Room"] } }),
    card("The Eldest Reborn", "Enchantment Saga", ME, { counters: { lore: 2 } }),
    card("a face-down card", "Creature", ME, { card_name: null, face_up: false, power: 2, toughness: 2, image: null, art_crop: null }),
    ...lands(ME, [["Forest", 4, 1], ["Plains", 2, 2]]),
  ];
  const theirs = [
    creature("Wind Drake", THEM, 2, 2),
    card("Saproling", "Token Creature Saproling", THEM, { power: 1, toughness: 1, status: { token: true } }),
    card("Saproling", "Token Creature Saproling", THEM, { power: 1, toughness: 1, status: { token: true } }),
    card("Saproling", "Token Creature Saproling", THEM, { power: 1, toughness: 1, status: { token: true } }),
    card("Saproling", "Token Creature Saproling", THEM, { power: 1, toughness: 1, status: { token: true } }),
    ...lands(THEM, [["Island", 5, 5], ["Swamp", 2, 0]]),
  ];
  const view = game(mine, theirs, HAND(), {
    exile: [exiled],
    phased_out: [creature("Frost Titan", ME, 6, 6)],
    marks: { day_night: "night" },
  });
  Object.assign(view.players[0], {
    counters: { poison: 3, energy: 5 },
    mana_pool: { floating: { R: 2, G: 1 } },
    marks: {
      monarch: true,
      citys_blessing: true,
      speed: 3,
      ring_temptations: 2,
      ring_bearer_id: bear.id,
      dungeon: { card_id: "d", name: "Undercity", room: "Forge" },
      extra_turns: 1,
    },
  });
  view.players[1].counters = { poison: 1 };
  return view;
}

const SEEN: [string, string][] = [
  ["Counterspell", "Instant"],
  ["Sengir Vampire", "Creature"],
  ["Thoughtseize", "Sorcery"],
  ["Jace, the Mind Sculptor", "Legendary Planeswalker"],
  ["Watery Grave", "Land"],
  ["Lightning Strike", "Instant"],
  ["Elder Gargaroth", "Creature"],
];

/** Their hand with `count` of its seven cards known, and two of ours known to them. */
function known(view: GameView, count: number): GameView {
  view.players[1].hand_count = 7;
  view.known_cards = { [ME]: { hand: SEEN.slice(0, count).map(([name, type]) => card(name, type, THEM, { zone: "hand" })) } };
  view.hand_known_to_opponents = { [ME]: view.hands[ME].slice(1, 3).map((c) => c.id) };
  return view;
}

export function board(name: BoardName): { view: GameView; playable: Record<string, string[]> } {
  next = 0;
  let view: GameView;
  if (name === "states") {
    view = states();
  } else if (name === "early") {
    view = game(
      [creature("Grizzly Bears", ME, 2, 2, { summoning_sick: true }), ...lands(ME, [["Plains", 2, 0], ["Forest", 1, 0]])],
      lands(THEM, [["Island", 2, 0]]),
      HAND(),
    );
  } else if (name === "normal") {
    view = game(
      [creature("Grizzly Bears", ME, 2, 2), creature("Serra Angel", ME, 4, 4, { tapped: true }), card("Sol Ring", "Artifact", ME), ...lands(ME, [["Plains", 3, 1], ["Forest", 2, 0]])],
      [creature("Wind Drake", THEM, 2, 2), creature("Sengir Vampire", THEM, 4, 4), ...lands(THEM, [["Island", 3, 2], ["Swamp", 2, 0]])],
      HAND().slice(0, 4),
    );
  } else if (name === "known3") {
    view = known(board("normal").view, 3);
  } else if (name === "known7") {
    view = known(game(crowdedMine(), crowdedTheirs(), HAND()), 7);
  } else if (name === "crowded") {
    view = game(crowdedMine(), crowdedTheirs(), HAND());
  } else {
    const mine = crowdedMine();
    const theirs = crowdedTheirs();
    const attacks = [
      { attacker: mine[0].id, defender: THEM, blockers: [theirs[0].id] },
      { attacker: mine[1].id, defender: THEM, blockers: [] },
      { attacker: mine[3].id, defender: theirs[7].id, blockers: [theirs[1].id] },
    ];
    for (const { attacker } of attacks) mine.find((c) => c.id === attacker)!.tapped = true;
    view = game(mine, theirs, HAND(), { step: "declare_blockers", combat: { attacks } });
  }
  const hand = view.hands[ME];
  return { view, playable: { [hand[0].id]: ["cast"], [hand[2].id]: ["play_land"] } };
}
