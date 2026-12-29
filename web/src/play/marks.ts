// What the board lights and draws from the choices not yet sent.
import type { Board } from "../api/types";
import type { Mark } from "../cards/describe";
import type { GameView } from "../cards/types";
import { payers, paying } from "../game/costs";
import type { State } from "../game/store";
import { actions } from "../logic/actions";
import { control } from "../logic/control";
import { targeting } from "../logic/targeting";

export function marksOf(board: Board, state: State): Record<string, Mark> {
  const marks: Record<string, Mark> = {};
  const light = (ids: Iterable<string>, mark: Mark) => {
    for (const id of ids) marks[id] = mark;
  };
  const action = state.action;
  if (action) {
    for (const tapped of (state.preview?.tapped ?? []) as Array<{ card_id: string }>) marks[tapped.card_id] = "paying";
    light(action.pinned.map((p) => p.card_id), "paying");
    const slot = action.slots[actions.targetSlotIndex(action)];
    // targets first, then what pays
    const aiming = slot && action.affordance && (slot.count === null || slot.targets.length < slot.count);
    if (aiming) light(targeting.candidateIds(action.affordance!, slot), "candidate");
    if (!aiming || action.costFocus != null || action.slots.every((s) => s.targets.length >= s.minimum)) light(payers(action), "candidate");
    const costs = action.affordance?.object_costs;
    for (const offer of [costs?.crew, costs?.station]) light((offer?.candidates ?? []).map((c) => c.id), "candidate");
    light(action.slots.flatMap((s) => s.targets), "chosen");
    light([...action.crewing, ...action.convoke, ...action.improvise, ...(action.tapping ? [action.tapping] : [])], "chosen");
    light(action.freeTargets, "chosen");
    light(paying(action), "chosen");
  }
  const pending = board.pending_decision;
  if (pending && control.decisionIsMine(board, pending)) {
    light((state.decisionDraft.targets as string[] | undefined) ?? [], "chosen");
    light((state.decisionDraft.card_ids as string[] | undefined) ?? [], "chosen");
    light(((state.decisionDraft.pinned as Array<{ card_id: string }> | undefined) ?? []).map((p) => p.card_id), "paying");
  }
  if (state.pendingBlocker) marks[state.pendingBlocker] = "chosen";
  return marks;
}

/** The view with the attacks and blocks being drafted, so that they move. */
export function drafted(board: Board, state: State): GameView {
  const view = board as unknown as GameView;
  const draft = Object.entries(state.combatDraft);
  const kind = board.pending_decision?.kind;
  if (!draft.length || (kind !== "declare_attackers" && kind !== "declare_blockers")) return view;
  const attacks = [...(view.combat?.attacks ?? [])];
  for (const [from, to] of draft) {
    if (kind === "declare_attackers") attacks.push({ attacker: from, defender: to, blockers: [] });
    else {
      const at = attacks.findIndex((a) => a.attacker === to);
      if (at >= 0) attacks[at] = { ...attacks[at], blockers: [...attacks[at].blockers, from] };
    }
  }
  return { ...view, combat: { attacks } };
}
