/** What the confirm button says, and why it cannot be pressed. */
import type { Board, Question } from "../api/types";
import { decisions, type Control, type DecisionDraft, type ViewModel } from "../logic/decisions";
import { ordersAll } from "./kinds";

/** The engine's words, left out where the title says them already. */
export function promptLine(question: Question): string {
  const { kind, prompt } = question;
  if (kind === "mulligan" || kind.startsWith("declare_") || kind === "choose_a_mode") return "";
  return prompt.charAt(0).toUpperCase() + prompt.slice(1);
}

export function nameOf(board: Board, question: Question, id: string): string {
  if (board.players.some((p) => p.username === id)) return id;
  const cards = [...board.battlefield, ...board.exile, ...Object.values(board.hands).flat(), ...Object.values(board.graveyards).flat()];
  const found = [...cards, ...board.stack].find((c) => c.id === id) ?? question.card_details?.find((c) => c.id === id);
  const at = question.cards?.indexOf(id) ?? -1;
  return found?.name ?? (at >= 0 ? question.card_labels?.[at] : undefined) ?? id;
}

const list = (board: Board, question: Question, ids: string[]) =>
  ids.length === 1 ? nameOf(board, question, ids[0]) : `${ids.length} cards`;

/** Where a lane's cards go, read off the label the question carries. */
function goes(label: string, n: string): string {
  if (/exile/i.test(label)) return `exile ${n}${/face down/i.test(label) ? " face down" : ""}`;
  if (/graveyard/i.test(label)) return `${n} to graveyard`;
  if (/hand/i.test(label)) return `${n} to hand`;
  if (/battlefield/i.test(label)) return `${n} onto the battlefield`;
  if (/reveal/i.test(label)) return `reveal ${n}`;
  if (/bottom/i.test(label)) return `${n} to bottom`;
  return /top/i.test(label) ? `${n} on top` : `${n} to library`;
}

/** What a split sends, lane by lane; an empty lane is not said. */
export function splitWords(movedLabel: string, moved: number, keptLabel: string, kept: number): string {
  const lanes = [
    { label: movedLabel, n: moved },
    { label: keptLabel, n: kept },
  ].filter((lane) => lane.n > 0);
  const onTop = (label: string) => goes(label, "").trim() === "on top";
  // what stays on top is said first
  if (lanes.length === 2 && onTop(lanes[1].label) && !onTop(lanes[0].label)) lanes.reverse();
  const all = lanes.length === 1 && lanes[0].n > 1;
  const said = lanes.map((lane) => goes(lane.label, all ? `all ${lane.n}` : `${lane.n}`)).join(", ");
  if (all && onTop(lanes[0].label)) return `Keep ${said}`;
  return said.charAt(0).toUpperCase() + said.slice(1);
}

const ENERGY: Record<string, string> = { pay_energy_amount: "energy", pay_life_amount: "life" };

export function confirmWords(board: Board, question: Question, view: ViewModel, draft: DecisionDraft): string {
  const chosen = (draft.card_ids as string[] | undefined) ?? [];
  const targets = (draft.targets as string[] | undefined) ?? [];
  const value = (draft.amount as number | undefined) ?? 0;
  switch (question.kind) {
    case "pay_life":
      return `Pay ${question.amount} life`;
    case "pay_energy":
      return `Pay ${question.amount} energy`;
    case "choose_pile":
      return "Take pile one";
    case "pay_energy_amount":
    case "pay_life_amount":
      return `Pay ${value} ${ENERGY[question.kind]}`;
    case "choose_an_amount":
      return `Choose ${value}`;
    case "choose_cards":
      return chosen.length ? `Choose ${list(board, question, chosen)}` : (view.submit?.label ?? "Choose");
    case "dredge":
      return chosen.length ? `Dredge ${list(board, question, chosen)}` : "Draw normally";
    case "choose_targets":
      return targets.length ? `Target ${list(board, question, targets)}` : question.target_minimum ? "Choose a target" : "Target nothing";
    case "choose_players":
      return chosen.length ? `Choose ${chosen.join(", ")}` : "Choose nobody";
    case "choose_a_mode":
    case "choose_a_quality":
      return draft.choice ? `Choose ${optionText(question, draft.choice as string)}` : "Choose";
    case "pay_mana": {
      const pins = (draft.pinned as unknown[] | undefined) ?? [];
      return pins.length ? `Pay with ${pins.length} source${pins.length > 1 ? "s" : ""}` : "Pay";
    }
    case "assign_combat_damage":
      return "Assign damage";
  }
  if (view.kind === "scry" || view.kind === "surveil") {
    const split = view.controls[0] as Extract<Control, { type: "split" }>;
    const moved = split.cards.filter((c) => c.moved).length;
    return splitWords(split.movedLabel, moved, split.keptLabel, split.cards.length - moved);
  }
  return view.submit?.label ?? "Confirm";
}

/** Where the shown order is itself the answer: it, with the words for it. */
export function orderAnswer(question: Question, draft: DecisionDraft) {
  if (question.kind === "order_triggers") {
    const order = decisions.shownTriggerOrder(question, draft);
    return { order, answer: decisions.viewModel(question, { order }).submit!.answer, words: "Put on the stack" };
  }
  if (!ordersAll(question)) return null;
  const offered = question.cards ?? [];
  const drafted = (draft.card_ids as string[] | undefined) ?? [];
  const order = drafted.length === offered.length ? drafted : offered;
  return { order, answer: { card_ids: order } as Record<string, unknown>, words: "Confirm this order" };
}

/** Why the answer is not legal yet, or null. */
export function whyNot(question: Question, view: ViewModel, draft: DecisionDraft): string | null {
  if (!view.submit || view.submit.enabled) return null;
  const n = ((draft[question.kind === "choose_targets" ? "targets" : "card_ids"] as string[] | undefined) ?? []).length;
  const control = view.controls[0];
  if (question.kind === "choose_cards" || question.kind === "choose_players") {
    const want = question.amount ?? 0;
    if (question.exact !== false) return n < want ? `Pick ${want - n} more` : `Pick ${n - want} fewer`;
    return `Pick at most ${want}`;
  }
  if (question.kind === "choose_targets") {
    const min = question.target_minimum ?? 0;
    return n < min ? `Pick ${min - n} more target${min - n > 1 ? "s" : ""}` : "Too many targets";
  }
  if (control?.type === "damage") {
    const total = control.rows.reduce((sum, row) => sum + row.amount, 0);
    return `${total} of ${question.amount} damage assigned`;
  }
  if (control?.type === "split") {
    const hint = (control as { countHint?: string | null }).countHint;
    return `Move ${hint ?? "other cards"} to ${control.movedLabel}`;
  }
  if (control?.type === "order") return "Order every ability";
  if (question.affirmative_is_legal === false) return "You cannot pay this";
  if (control?.type === "number") return `Choose 0 to ${question.amount}`;
  return "Choose an option";
}

const COLOURS: Record<string, string> = { W: "White", U: "Blue", B: "Black", R: "Red", G: "Green", C: "Colorless" };

export const optionText = (question: Question, option: string) =>
  question.quality === "color" ? (COLOURS[option] ?? option) : option;
