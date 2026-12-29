import * as raw from "../../../ui/decisions.js";
import type { Card, Question } from "../api/types";

/** What the player has chosen so far; the keys are those each view model reads. */
export type DecisionDraft = Record<string, unknown>;
export type Control =
  | { type: "options"; multi: boolean; items: Array<{ id: string; label: string; selected: boolean; disabled: boolean }> }
  | { type: "number"; min: number; max: number | null; value: number }
  | { type: "text"; value: string }
  | { type: "targets"; slots: Array<{ label: string; targets: string[] }>; affordance: unknown }
  | {
      type: "split";
      cards: Array<{ id: string; label: string; moved: boolean }>;
      movedLabel: string;
      keptLabel: string;
      order: string[];
    }
  | { type: "order"; items: Array<{ id: string; label: string; selected: boolean; position: number }> }
  | { type: "damage"; rows: Array<{ key: string; label: string; amount: number }> };
export type ViewModel = {
  kind: string;
  title: string;
  prompt: string;
  controls: Control[];
  submit: { label: string; enabled: boolean; answer: Record<string, unknown> } | null;
  secondary: { label: string; answer: Record<string, unknown> } | null;
  remaining: number | null;
};

export const decisions = raw as unknown as {
  viewModel(question: Question, draft: DecisionDraft): ViewModel;
  usesDecisionWindow(question: Question): boolean;
  usesDecisionPopover(question: Question): boolean;
  decisionCards(question: Question): Array<Partial<Card> & { id: string; name: string }>;
  toggleChoice(chosen: string[] | undefined, id: string, max: number | null | undefined): string[];
  placeInList(list: string[], id: string, index: number): string[];
  placeInSplit(
    moved: string[],
    order: string[],
    id: string,
    lane: "kept" | "moved",
    index: number,
  ): { moved: string[]; order: string[] };
  shownTriggerOrder(question: Question, draft: DecisionDraft): string[];
  damageTargetKey(target: { id: string; kind: string }): string;
};
