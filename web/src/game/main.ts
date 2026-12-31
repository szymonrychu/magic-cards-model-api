// The main button: what it says and what it does. Pure, so that a key, a
// finger and an agent all get the same thing.
import type { Board, Question } from "../api/types";
import type { Action } from "../logic/actions";
import { control } from "../logic/control";
import type { ViewModel } from "../logic/decisions";
import { priority } from "../logic/priority";
import { confirmWords, orderAnswer } from "../questions/words";
import { paid, ready } from "./costs";
import type { State } from "./store";

export type MainRun = "stop" | "keep" | "opening" | "attack" | "block" | "decide" | "fire" | "advance" | "onward" | "pass";

export interface MainAction {
  label: string;
  run: MainRun | null;
  disabled: boolean;
  /** Changes whenever a press would do something else. */
  meaning: string;
  /** For "decide", where it is not what the draft says by itself. */
  answer?: Record<string, unknown>;
}

/** What passing priority on an empty stack leads to, on our own turn. */
const NEXT: Record<string, string> = {
  upkeep: "To draw",
  draw: "To main phase",
  precombat_main: "To combat",
  beginning_of_combat: "To attackers",
  declare_attackers: "To blocks",
  declare_blockers: "To damage",
  first_strike_damage: "To damage",
  combat_damage: "After damage",
  end_of_combat: "To second main",
  postcombat_main: "To end step",
  end_step: "End turn",
};

const VERBS: Record<Action["kind"], string> = {
  cast: "Cast",
  activate: "Activate",
  crew: "Crew",
  station: "Station",
  special: "Do it",
  cycle: "Cycle",
};

export const actionVerb = (action: Action) => (action.kind === "special" ? (action.keyword ?? VERBS.special) : VERBS[action.kind]);

function choose(board: Board, state: State, question: Question | null, view: ViewModel | null, onward?: string): [string, MainRun | null, boolean?, Record<string, unknown>?] {
  const you = board.you ?? "";
  if (board.winner || board.drawn) return ["Game over", null];
  // a question comes first, before the game too: its window is what shows
  const pregame = question && control.decisionIsMine(board, question) ? null : board.pregame;
  if (pregame) {
    if (state.folded) return ["Answer the question", "decide"];
    if (pregame.step === "mulligan" && pregame.awaiting_mulligan.includes(you)) {
      const owed = pregame.cards_to_bottom?.[you] ?? 0;
      const bottom = ((state.decisionDraft.bottom as string[] | undefined) ?? []).length;
      return bottom === owed ? ["Keep hand", "keep"] : [`Bottom ${owed - bottom} more`, null];
    }
    return pregame.opening_hand_actor === you ? ["Done", "opening"] : ["Opponent chooses", null];
  }
  if (question && control.decisionIsMine(board, question)) {
    const count = Object.keys(state.combatDraft).length;
    if (question.kind === "declare_attackers") return [count ? `Attack with ${count}` : "No attack", "attack"];
    if (question.kind === "declare_blockers") return [count ? `Block with ${count}` : "No block", "block"];
    const order = orderAnswer(question, state.decisionDraft);
    if (order) return [order.words, "decide", false, order.answer];
    // a mulligan is not what a press should drift to: the button keeps
    if (question.kind === "mulligan" && view?.secondary) return [view.secondary.label, "decide", false, view.secondary.answer];
    if (view?.submit) {
      const none = !(state.decisionDraft.card_ids as string[] | undefined)?.length && ["choose_cards", "choose_players"].includes(question.kind);
      const words = none && view.secondary ? view.secondary.label : confirmWords(board, question, view, state.decisionDraft);
      return [words, "decide", !view.submit.enabled];
    }
    return [view?.title ?? "Choose", null];
  }
  const action = state.action;
  if (action) {
    if (ready({ ...action, done: true })) {
      return [`${actionVerb(action)} ${action.kind === "cast" ? action.card.name : ""}`.trim(), "fire"];
    }
    const open = action.slots.some((slot) => slot.targets.length < slot.minimum);
    return [open ? "Choose a target" : paid(action) ? `${actionVerb(action)}: choose` : "Pay the cost", null];
  }
  if (state.ask) return ["Choose X", null];
  if (question) return ["Opponent decides", null];
  if (priority.advanceOffered(board)) return ["Next step", "advance"];
  if (!priority.passButtonsFor(board).includes("pass")) return ["Opponent's move", null];
  // the stack is sent top first
  const top = board.stack[0];
  if (top) return [`Resolve ${top.name}`, "pass"];
  // where the server passes, the button runs on to the next stop
  if (onward) return [onward, "onward"];
  const mine = control.decidesFor(board).has(board.active_player ?? "");
  return [(mine && NEXT[priority.stepPosition(board)]) || "Pass", "pass"];
}

export function mainAction(
  board: Board,
  state: State,
  running: boolean,
  view: ViewModel | null,
  onward?: string,
): MainAction {
  const question = board.pending_decision ?? null;
  const [label, run, disabled, answer] = running ? (["Stop", "stop"] as const) : choose(board, state, question, view, onward);
  const top = board.stack[0];
  return {
    label,
    run,
    disabled: run === null || !!disabled,
    answer,
    meaning: [run, label, board.turn_number, board.step, top?.id, question?.generation, state.action?.cardId].join("|"),
  };
}
