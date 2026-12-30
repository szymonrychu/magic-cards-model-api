/** A game view split into what the board draws: two rows a seat, with piles,
 * tucked cards and the flags combat and the rules give each card. */
import { boardLayout } from "../logic/js/board_layout.js";
import { isCreature, type CardFlags, type Mark } from "../cards/describe";
import type { CardView, GameView, PlayerView } from "../cards/types";
import type { RowName, Slot } from "./layout";

export interface Tucked {
  card: CardView;
  flags: CardFlags;
}

export interface Entry {
  card: CardView;
  under: Tucked[];
  flags: CardFlags;
  /** Never covered by the next card: in combat, or something points at it. */
  open?: boolean;
  /** Ids of the cards a pile stands for. */
  ids: string[];
}

export interface BoardModel {
  me: PlayerView;
  opp: PlayerView;
  rows: Record<RowName, Entry[]>;
  hand: Entry[];
  oppHand: number;
  /** The cards of their hand we know, in an order that does not move. */
  oppKnown: CardView[];
}

export interface ModelOptions {
  /** Card id to the kinds of action it offers right now. */
  playable?: Record<string, string[]>;
  /** Cards that must stand alone, such as targets. */
  opened?: string[];
  /** Card ids in the order last seen. */
  order?: string[];
  marks?: Record<string, Mark>;
  /** Equal cards pile from this many. */
  threshold: number;
}

/** The battlefield and the phased out permanents in the order last seen, which
 * the engine loses when a card phases; cards not seen yet follow as they come. */
function inPlace(battlefield: CardView[], phased: CardView[], order: string[]): CardView[] {
  const seen = new Map(order.map((id, at) => [id, at]));
  const place = (card: CardView) => seen.get(card.id) ?? order.length;
  return [...battlefield, ...phased].sort((a, b) => place(a) - place(b));
}

function pileKey({ card, under, flags }: Entry): string | null {
  if (under.length || !card.face_up || flags.attacking || flags.blocking) return null;
  const rest: Partial<CardView> = { ...card };
  delete rest.id;
  return JSON.stringify([rest, flags]);
}

function piles(entries: Entry[], threshold: number, opened: Set<string>): Entry[] {
  const groups = new Map<string, Entry[]>();
  for (const entry of entries) {
    const key = opened.has(entry.card.id) ? null : pileKey(entry);
    if (key === null) continue;
    groups.set(key, [...(groups.get(key) ?? []), entry]);
  }
  const done = new Set<Entry[]>();
  return entries.flatMap((entry) => {
    const key = opened.has(entry.card.id) ? null : pileKey(entry);
    const group = key === null ? undefined : groups.get(key);
    if (!group || group.length < threshold) return [entry];
    if (done.has(group)) return [];
    done.add(group);
    const ids = group.map((e) => e.card.id);
    return [{ ...entry, ids, flags: { ...entry.flags, count: ids.length } }];
  });
}

/** The cards of their hand to draw face up: all of it while we control them
 * (the server then sends the hand), else those we know. */
export function knownInHand(view: GameView): CardView[] {
  const me = view.players.find((p) => p.username === view.you) ?? view.players[0];
  const opp = view.players.find((p) => p !== me);
  if (!opp) return [];
  const sent = view.hands[opp.username] ?? [];
  const known = sent.length ? sent : (view.known_cards?.[me.username]?.hand ?? []).filter((card) => card.owner === opp.username);
  return [...known]
    .sort((a, b) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id))
    .slice(0, opp.hand_count);
}

/** What combat, the Ring and phasing say about a card, and what is exiled with
 * it: the same words on the board and on the large card. */
export function ruleFlags(view: GameView): (card: CardView) => CardFlags {
  const attacks = view.combat?.attacks ?? [];
  const attackers = new Set(attacks.map((a) => a.attacker));
  const blockers = new Set(attacks.flatMap((a) => a.blockers));
  const away = new Set((view.phased_out ?? []).map((card) => card.id));
  const bearers = new Set(view.players.map((p) => p.marks?.ring_bearer_id));
  return (card) => ({
    attacking: attackers.has(card.id),
    blocking: blockers.has(card.id),
    phased: away.has(card.id),
    ringBearer: bearers.has(card.id),
    linked: view.exile.filter((c) => c.exile_pile?.linked_permanent_id === card.id).length || undefined,
  });
}

export function boardModel(view: GameView, options: ModelOptions): BoardModel {
  const me = view.players.find((p) => p.username === view.you) ?? view.players[0];
  const opp = view.players.find((p) => p !== me) ?? me;
  const phased = view.phased_out ?? [];
  const split = boardLayout({ battlefield: inPlace(view.battlefield, phased, options.order ?? []), exile: view.exile }) as unknown as {
    seats: Record<string, { lands: { card: CardView; under: CardView[] }[]; main: { card: CardView; under: CardView[] }[] }>;
  };
  const flagsByRule = ruleFlags(view);
  const playable = options.playable ?? {};
  const opened = new Set(options.opened);
  const flagsOf = (card: CardView): CardFlags => ({
    ...flagsByRule(card),
    playable: !!playable[card.id]?.length,
    mark: options.marks?.[card.id],
  });
  const entry = (card: CardView, under: CardView[]): Entry => {
    const flags = { ...flagsOf(card), linked: under.filter((c) => c.zone === "exile").length || undefined };
    return {
      card,
      under: under.map((c) => ({ card: c, flags: flagsOf(c) })),
      ids: [card.id],
      flags,
      open: flags.attacking || flags.blocking || opened.has(card.id),
    };
  };
  const row = (seat: PlayerView, kind: "lands" | "main") => {
    const found = (split.seats[seat.username]?.[kind] ?? []).map((e) => entry(e.card, e.under));
    // untapped lands first; creatures before the other permanents
    found.sort((a, b) =>
      kind === "lands"
        ? Number(a.card.tapped) - Number(b.card.tapped)
        : Number(isCreature(b.card)) - Number(isCreature(a.card)),
    );
    return piles(found, options.threshold, opened);
  };
  const shownToThem = new Set(view.hand_known_to_opponents?.[me.username]);
  return {
    me,
    opp,
    rows: {
      oppLands: row(opp, "lands"),
      oppCreatures: row(opp, "main"),
      myCreatures: row(me, "main"),
      myLands: row(me, "lands"),
    },
    hand: (view.hands[me.username] ?? []).map((card) => {
      const found = entry(card, []);
      found.flags.seenByOpponent = shownToThem.has(card.id);
      return found;
    }),
    oppHand: opp.hand_count,
    oppKnown: knownInHand(view),
  };
}

export function slotOf(entry: Entry): Slot {
  return {
    tapped: entry.card.tapped,
    under: entry.under.map((u) => u.card.tapped),
    pile: entry.ids.length > 1,
    open: entry.open,
  };
}
