// What a tap on a card means. Pure: ported from ui/app.js, which goes with the
// old UI.
import type { Board, Card } from "../api/types";
import type { Action } from "../logic/actions";
import { control } from "../logic/control";
import { mana, type Ability } from "../logic/mana";
import type { HandPlan, PermanentMenuPlan } from "../logic/menus";

/** CR 712.8a: off the battlefield a double-faced card has its front face only. */
function playsALand(card: Card): boolean {
  const front = card.faces?.[0];
  return /land/i.test((front ? front.type_line : card.type_line) || "");
}

export function planHandCard(
  card: Card,
  action: Action | null,
): { kind: "cancel" } | { kind: "target"; id: string } | HandPlan {
  if (action && action.cardId === card.id) return { kind: "cancel" };
  if (action) return { kind: "target", id: card.id };
  const isLand = playsALand(card);
  const special = (card.special_actions || {}) as Record<string, unknown>;
  const specials = Object.keys(special).filter((key) => key !== "cycling");
  const cycling = (special.cycling as unknown[] | null | undefined) || [];
  const spellFaces = card.cast?.spell_faces || [];
  const landFaceEntry = (card.faces || []).find((face) => face.land_face);
  const landFace = !isLand && landFaceEntry ? (landFaceEntry.name ?? null) : null;
  const heads = (isLand ? 0 : Math.max(1, spellFaces.length)) + (landFace ? 1 : 0);
  if (heads <= 1 && !specials.length && !cycling.length) {
    return isLand ? { kind: "land" } : { kind: "cast" };
  }
  return { kind: "menu", isLand, specials, cycling, landFace, spellFaces };
}

export type PermanentPlan =
  | { kind: "pin" }
  | { kind: "pin_decision" }
  | { kind: "attack" }
  | { kind: "block" }
  | { kind: "target"; id: string }
  | { kind: "none"; reason?: string }
  | PermanentMenuPlan;

/** `board.pending_decision` is the question standing, read or remembered. */
export function planPermanent(card: Card, action: Action | null, board: Board): PermanentPlan {
  const seat = control.actingAs(board);
  const pending = control.decisionIsMine(board, board.pending_decision) ? board.pending_decision! : null;
  const hasMana = (card.abilities || []).some((a) => a.is_mana_ability);
  if (!action && pending?.kind === "pay_mana" && card.controller === seat && hasMana) {
    return { kind: "pin_decision" };
  }
  if (action || pending?.kind === "choose_targets") {
    const isCandidate = Boolean(action?.affordance?.candidates.some((c) => c.id === card.id));
    const taps = action?.kind === "crew" || action?.kind === "station";
    if (action && !taps && card.controller === seat && hasMana && !isCandidate) return { kind: "pin" };
    return { kind: "target", id: card.id };
  }
  if (card.controller === seat && board.active_player === seat && pending?.kind === "declare_attackers") {
    return { kind: "attack" };
  }
  if (board.active_player !== seat && pending?.kind === "declare_blockers") return { kind: "block" };
  if (!control.decidesFor(board).has(card.controller ?? "")) return { kind: "none" };
  const abilities = card.abilities || [];
  const type = card.type_line || "";
  const keywords = (card.keywords || []).map((k) => String(k).toLowerCase());
  // Not every Vehicle prints Crew: some animate by an ordinary ability.
  const vehicle = /vehicle/i.test(type) && (!card.oracle_text || /\bcrew\b/i.test(card.oracle_text));
  const flags = {
    station: keywords.includes("station"),
    equipment: /\bequipment\b/i.test(type),
    room: /\broom\b/i.test(type),
    levelUp: keywords.includes("level up"),
    reconfigure: keywords.includes("reconfigure"),
  };
  const keyworded = vehicle || Object.values(flags).some(Boolean);
  if (!abilities.length && !keyworded) return { kind: "none", reason: `${card.name} has no activated abilities` };
  if (abilities.length === 1 && !keyworded) return { kind: "activate", abilityIndex: 0 };
  return { kind: "menu", abilities, vehicle, ...flags };
}

export type PinPlan =
  | { kind: "unpin" }
  | { kind: "ability"; abilities: Ability[] }
  | { kind: "colour"; abilityIndex: number | null; colors: string[] }
  | { kind: "pin"; abilityIndex: number | null; color: string | null };

/** What a tap on a mana source means while paying. */
export function planPin(card: Card, pinned: Array<{ card_id: string }>): PinPlan {
  if (pinned.some((p) => p.card_id === card.id)) return { kind: "unpin" };
  const abilities = mana.manaAbilities(card);
  if (abilities.length > 1) return { kind: "ability", abilities };
  return planPinnedAbility(card, abilities.length ? abilities[0].index : 0, false);
}

/** `abilityIndex` goes on the wire only when it says something: a choice among
 * several, or a cost that is more than {T} (CR 605.3a). */
export function planPinnedAbility(card: Card, index: number, named = true): PinPlan {
  const cost = mana.manaAbilities(card).find((a) => a.index === index)?.cost;
  const abilityIndex = named || (cost && cost.trim() !== "{T}") ? index : null;
  const colors = mana.colorChoices(card, index);
  if (colors.length > 1) return { kind: "colour", abilityIndex, colors };
  return { kind: "pin", abilityIndex, color: colors[0] ?? null };
}
