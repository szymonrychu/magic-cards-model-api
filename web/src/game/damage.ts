import type { Question } from "../api/types";
import { decisions } from "../logic/decisions";

/** A legal way to divide combat damage, so that one press confirms it: lethal
 * in order, the rest on the player or planeswalker with trample, else on the
 * last blocker (CR 510.1c, 702.19b). */
export function legalSplit(question: Question): Record<string, number> {
  const targets = question.targets ?? [];
  const lethal = question.lethal_damage ?? [];
  // the cards of the question are the attacker and its blockers: a blocker may need nothing too
  const past = question.trample ? targets.find((t) => !question.cards?.includes(t.id)) : undefined;
  const blockers = targets.map((t, i) => ({ key: decisions.damageTargetKey(t), lethal: lethal[i] ?? 0 })).filter((t) => t.lethal > 0);
  const split: Record<string, number> = {};
  let left = question.amount ?? 0;
  for (const { key, lethal } of blockers) {
    split[key] = Math.min(lethal, left);
    left -= split[key];
  }
  const spare = past ?? (blockers.length ? undefined : targets.at(-1));
  const last = spare ? decisions.damageTargetKey(spare) : blockers.at(-1)?.key;
  if (last) split[last] = (split[last] ?? 0) + left;
  return split;
}
