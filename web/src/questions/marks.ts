/** What the board should show for the open question: the cards that can be
 * picked (green, never piled), the combat being declared, and, while the
 * question is folded, the main button that brings it back. */
import type { Board } from "../api/types";
import type { Controller } from "../game/controller";
import type { State } from "../game/store";
import { combat } from "../logic/combat";
import { control } from "../logic/control";
import { widgetFor } from "./kinds";

export function pickableIds(board: Board): string[] {
  const question = board.pending_decision;
  if (!question || !control.decisionIsMine(board, question)) return [];
  switch (question.kind) {
    case "declare_attackers":
      return combat.attackCandidates(board).map((c) => c.id!);
    case "declare_blockers": {
      const attacking = (board.combat.attacks ?? []).map((a) => a.attacker);
      return [...combat.blockCandidates(board).map((c) => c.id!), ...attacking];
    }
    case "pay_mana":
      return question.mana_sources ?? [];
  }
  const widget = widgetFor(board, question);
  if (widget !== "board") return [];
  return question.kind === "choose_targets" ? (question.targets ?? []).map((t) => t.id) : (question.cards ?? []);
}

function withDraft(board: Board, state: State): Board {
  const kind = board.pending_decision?.kind;
  const draft = Object.entries(state.combatDraft);
  const attacks = board.combat.attacks ?? [];
  if (kind === "declare_attackers") {
    const added = draft.map(([attacker, defender]) => ({ attacker, defender, blockers: [] as string[] }));
    return { ...board, combat: { ...board.combat, attacks: added } };
  }
  if (kind === "declare_blockers") {
    const blocked = attacks.map((a) => ({
      ...a,
      blockers: draft.filter(([, attacker]) => attacker === a.attacker).map(([blocker]) => blocker),
    }));
    return { ...board, combat: { ...board.combat, attacks: blocked } };
  }
  return board;
}

export function questionMarks(controller: Controller, state: State) {
  const board = controller.board();
  const question = board?.pending_decision;
  if (!board || !question || !control.decisionIsMine(board, question)) return null;
  const ids = pickableIds(board);
  return {
    view: withDraft(board, state),
    playable: Object.fromEntries(ids.map((id) => [id, ["question"]])),
    opened: ids,
    main: state.folded ? { label: "Answer the question", onMain: () => controller.fold(false) } : null,
  };
}
