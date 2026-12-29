import type { Board, Question } from "../api/types";

export type Widget = "two-way" | "number" | "options" | "picker" | "lane" | "board" | "combat" | "divide";

/** Every kind the engine can ask. A kind missing here fails
 * tests/test_ui_decision_coverage.py. `widgetFor` moves some of them on. */
export const WIDGET_BY_KIND: Record<string, Widget> = {
  may: "two-way",
  pay_life: "two-way",
  pay_energy: "two-way",
  pay_mana: "two-way",
  mulligan: "two-way",
  opening_hand_action: "two-way",
  put_on_top_or_bottom: "two-way",
  put_into_hand_or_graveyard: "two-way",
  choose_pile: "two-way",
  pay_energy_amount: "number",
  pay_life_amount: "number",
  choose_an_amount: "number",
  choose_a_mode: "options",
  choose_a_quality: "options",
  choose_players: "options",
  choose_cards: "picker",
  dredge: "picker",
  scry: "lane",
  surveil: "lane",
  order_triggers: "lane",
  choose_targets: "board",
  declare_attackers: "combat",
  declare_blockers: "combat",
  assign_combat_damage: "divide",
};

const HIDDEN_ZONES = ["graveyard", "exile", "library"];

/** The zone of `id` as the board shows it, or null when it is not on screen. */
export function zoneOf(board: Board, question: Question, id: string): string | null {
  if (board.battlefield.some((c) => c.id === id)) return "battlefield";
  if (board.stack.some((c) => c.id === id)) return "stack";
  if (board.players.some((p) => p.username === id)) return "player";
  if (Object.values(board.hands).some((h) => h.some((c) => c.id === id))) return "hand";
  if (board.exile.some((c) => c.id === id)) return "exile";
  if (Object.values(board.graveyards).some((g) => g.some((c) => c.id === id))) return "graveyard";
  const detail = question.card_details?.find((c) => c.id === id) as { zone?: string | null } | undefined;
  return detail?.zone ?? null;
}

/** The order of every offered card is the answer, so it is sorted, not picked. */
export const ordersAll = (question: Question) =>
  question.kind === "choose_cards" &&
  question.exact !== false &&
  (question.cards?.length ?? 0) >= 2 &&
  question.amount === question.cards?.length;

export function widgetFor(board: Board, question: Question): Widget | undefined {
  if (ordersAll(question)) return "lane";
  if (question.kind === "choose_cards") {
    const cards = question.cards ?? [];
    return cards.length && cards.every((id) => zoneOf(board, question, id) === "battlefield") ? "board" : "picker";
  }
  if (question.kind === "choose_targets") {
    const hidden = (question.targets ?? []).some((t) => HIDDEN_ZONES.includes(zoneOf(board, question, t.id) ?? ""));
    return hidden ? "picker" : "board";
  }
  return WIDGET_BY_KIND[question.kind];
}
