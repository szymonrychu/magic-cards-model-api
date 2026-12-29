/** Which arrows a board and the choices being made call for. Pure. */
import type { Board } from "../api/types";
import type { State } from "../game/store";
import { actions } from "../logic/actions";
import { control } from "../logic/control";
import { targeting } from "../logic/targeting";
import { drafted } from "../play/marks";

export type End = { card: string } | { stack: string } | { player: string } | { pile: "graveyard" | "exile"; player: string };

export type Kind = "mine" | "theirs" | "block" | "attack" | "buddy";

export interface Spec {
  from: End;
  to: End;
  kind: Kind;
  /** The target stopped being legal. */
  broken?: boolean;
}

export const keyOf = (end: End): string =>
  "pile" in end ? `${end.player}:${end.pile}` : "card" in end ? end.card : "stack" in end ? end.stack : end.player;

/** Where the thing with this id is now. */
export function endOf(board: Board, id: string): End {
  if (board.players.some((p) => p.username === id)) return { player: id };
  if (board.stack.some((o) => o.id === id)) return { stack: id };
  for (const [player, cards] of Object.entries(board.graveyards)) if (cards.some((c) => c.id === id)) return { pile: "graveyard", player };
  const exiled = board.exile.find((c) => c.id === id);
  if (exiled) return { pile: "exile", player: exiled.owner ?? exiled.controller ?? "" };
  return { card: id };
}

function targetsOf(board: Board, object: Board["stack"][number]): { to: End; broken: boolean }[] {
  const states = object.target_states ?? [];
  return (object.target_refs ?? []).flatMap((ref, i) => {
    const state = states[i];
    const broken = !!state && !state.legal;
    let to: End | null = null;
    if (ref.kind === "player") to = { player: ref.id };
    else if (ref.kind === "ability") to = board.stack.some((o) => o.id === ref.id) ? { stack: ref.id } : null;
    else if (ref.kind === "card") {
      // a card that went where this seat may not look is pointed at by nothing
      const zone = state ? state.zone : "battlefield";
      if (zone === "battlefield") to = { card: ref.id };
      else if (zone === "stack") to = { stack: ref.id };
      else if (zone === "graveyard" || zone === "exile") to = { pile: zone, player: state!.owner ?? "" };
    }
    return to ? [{ to, broken }] : [];
  });
}

export interface Aim {
  from: End;
  /** Ids that may be chosen next. */
  legal: string[];
  /** A target is still needed: the free arrow follows the pointer. */
  follow: boolean;
  chosen: string[];
}

/** None chosen yet, or fewer than it takes. */
const needs = (chosen: number, minimum: number) => chosen === 0 || chosen < minimum;

/** The target being chosen, if one is. */
export function aimOf(board: Board, state: State): Aim | null {
  const action = state.action;
  if (action) {
    if (!action.affordance) return null;
    const slot = action.slots[actions.targetSlotIndex(action)];
    const chosen = action.slots.flatMap((s) => s.targets);
    // every slot full: nothing to aim, the arrows to the chosen stay
    if (!slot && !chosen.length) return null;
    const open = !!slot && (slot.count === null || slot.targets.length < slot.count);
    const legal = open ? [...targeting.candidateIds(action.affordance, slot)].filter((id) => !slot.targets.includes(id)) : [];
    return { from: endOf(board, action.cardId), legal, follow: open && needs(slot.targets.length, slot.minimum), chosen };
  }
  const pending = board.pending_decision;
  if (!pending || pending.kind !== "choose_targets" || !control.decisionIsMine(board, pending) || !pending.source_card_id) return null;
  const chosen = (state.decisionDraft.targets as string[] | undefined) ?? [];
  const legal = ((pending.targets ?? []) as Array<{ id: string }>).map((t) => t.id).filter((id) => !chosen.includes(id));
  return { from: endOf(board, pending.source_card_id), legal, follow: needs(chosen.length, pending.target_minimum ?? 0), chosen };
}

export function arrowSpecs(board: Board, state: State): Spec[] {
  const specs: Spec[] = [];
  const you = board.you;
  for (const object of board.stack) {
    if (!object.id) continue;
    const kind = object.controller === you ? "mine" : "theirs";
    for (const { to, broken } of targetsOf(board, object)) specs.push({ from: { stack: object.id }, to, kind, broken });
  }
  const combat = drafted(board, state).combat;
  for (const attack of combat?.attacks ?? []) {
    for (const blocker of attack.blockers) specs.push({ from: { card: blocker }, to: { card: attack.attacker }, kind: "block" });
    // an attack at a player needs no arrow
    if (!board.players.some((p) => p.username === attack.defender)) {
      specs.push({ from: { card: attack.attacker }, to: { card: attack.defender }, kind: "attack" });
    }
  }
  const aim = aimOf(board, state);
  if (aim) for (const id of aim.chosen) specs.push({ from: aim.from, to: endOf(board, id), kind: "mine" });
  return specs;
}

/** Cards an arrow starts or ends on: they stay out of piles. */
export const pointedAt = (specs: Spec[]): string[] => specs.flatMap((s) => [s.from, s.to]).flatMap((end) => ("card" in end ? [end.card] : []));
