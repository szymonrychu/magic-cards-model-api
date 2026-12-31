// The mandatory non-mana costs of a cast or an activation (CR 118.3): which
// objects pay them, and under which field of the request they go.
import type { Affordance, Card } from "../api/types";
import { actions, type Action } from "../logic/actions";
import { targeting } from "../logic/targeting";

export type Cost = NonNullable<Affordance["mandatory_costs"]>[number];

/** Only those the player answers: without a key the engine asks by itself. */
export const costsOf = (action: Action): Cost[] => (action.affordance?.mandatory_costs ?? []).filter((cost) => cost.key);

/** Whether the card prints a cost the affordance has to be read for. */
export function printsCost(card: Card, abilityIndex: number | null): boolean {
  if (abilityIndex !== null) {
    const ability = card.abilities?.[abilityIndex];
    // what is left after the mana and tap symbols names something to give up
    return !ability?.loyalty && !!(ability?.cost ?? "").replace(/\{[^}]*\}|[,\s]/g, "");
  }
  const texts = [card.oracle_text, ...(card.faces ?? []).map((f) => (f as { oracle_text?: string | null }).oracle_text)];
  return texts.some((text) => /as an additional cost/i.test(text ?? ""));
}

export const chosen = (action: Action, i: number): string[] => action.costs?.[i] ?? [];

/** A keyword cost of another zone is not listed: the server names every one the
 * card has, `cast_options` only those of the zone it is in. */
export function alternativesFor(card: Card, affordance: Affordance | null): NonNullable<Affordance["alternative_costs"]> {
  return (affordance?.alternative_costs ?? []).filter(
    (a) => a.available || a.source !== "keyword" || card.cast_options?.some((o) => o.alternative_cost === a.alternative_cost),
  );
}

/** Entries that are alternatives of one another share a group. */
const groupOf = (cost: Cost, i: number) => cost.choice_group ?? -1 - i;

export function groups(action: Action): { group: number; entries: number[]; orPay: string | null }[] {
  const found = new Map<number, { group: number; entries: number[]; orPay: string | null }>();
  costsOf(action).forEach((cost, i) => {
    const group = groupOf(cost, i);
    const known = found.get(group) ?? { group, entries: [], orPay: null };
    known.entries.push(i);
    known.orPay ??= cost.or_pay ?? null;
    found.set(group, known);
  });
  return [...found.values()];
}

function met(action: Action, i: number): boolean {
  const cost = costsOf(action)[i];
  const n = chosen(action, i).length;
  // a choice among costs is made by naming something
  if (cost.count_is_x && action.xValue === null) return false;
  if (cost.choice_group !== null && cost.choice_group !== undefined && !n) return false;
  return n >= cost.minimum && n <= cost.maximum;
}

const paidGroup = (action: Action, g: { group: number; entries: number[] }) =>
  !!action.orPay?.includes(g.group) || g.entries.some((i) => met(action, i));

export const paid = (action: Action) => groups(action).every((g) => paidGroup(action, g));

/** Whether everything is there to send it. */
export function ready(action: Action): boolean {
  if (action.kind !== "cycle" && printsCost(action.card, action.abilityIndex) && !action.affordance) return false;
  return actions.readyToFire(action) && paid(action);
}

/** The cards to light as able to pay what is still owed. */
export function payers(action: Action): string[] {
  const costs = costsOf(action);
  return groups(action)
    .filter((g) => !paidGroup(action, g))
    .flatMap((g) => g.entries.flatMap((i) => costs[i].candidates.map((c) => c.id)));
}

export const paying = (action: Action): string[] => costsOf(action).flatMap((_, i) => chosen(action, i));

/** Whether a tap on `id` is about a cost. A target still to be named comes
 * first (CR 601.2c), unless the player turned to the cost. */
export function takes(action: Action, id: string): boolean {
  if (paying(action).includes(id)) return true;
  const costs = costsOf(action);
  if (!costs.some((cost) => cost.candidates.some((c) => c.id === id))) return false;
  if (action.costFocus !== null && action.costFocus !== undefined) return true;
  if (action.slots.some((s) => s.targets.includes(id))) return false;
  const slot = action.slots[actions.targetSlotIndex(action)];
  return !(slot && action.affordance && targeting.canFill(action.affordance, slot, id));
}

/** One card pays one cost; a full entry drops its oldest choice. */
export function toggle(action: Action, id: string): Action {
  const costs = costsOf(action);
  const lists = costs.map((_, i) => chosen(action, i));
  if (lists.some((list) => list.includes(id))) {
    return { ...action, costs: lists.map((list) => list.filter((x) => x !== id)) };
  }
  const offers = costs.map((cost, i) => (cost.candidates.some((c) => c.id === id) ? i : -1)).filter((i) => i >= 0);
  const owed = groups(action).filter((g) => !paidGroup(action, g)).flatMap((g) => g.entries);
  const focus = action.costFocus;
  const at = focus !== null && focus !== undefined && offers.includes(focus) ? focus : (offers.find((i) => owed.includes(i)) ?? offers[0]);
  if (at === undefined || costs[at].maximum < 1) return action;
  const group = groupOf(costs[at], at);
  return {
    ...action,
    orPay: (action.orPay ?? []).filter((g) => g !== group),
    costs: lists.map((list, i) => {
      if (i === at) return [...list, id].slice(-costs[at].maximum);
      return groupOf(costs[i], i) === group ? [] : list;
    }),
  };
}

export function payInstead(action: Action, group: number): Action {
  const costs = costsOf(action);
  const on = !action.orPay?.includes(group);
  return {
    ...action,
    orPay: on ? [...(action.orPay ?? []), group] : (action.orPay ?? []).filter((g) => g !== group),
    costs: costs.map((cost, i) => (on && groupOf(cost, i) === group ? [] : chosen(action, i))),
  };
}

/** A newer affordance: what can no longer pay is dropped. */
export function prune(action: Action): Action {
  if (!action.costs) return action;
  const lists = costsOf(action).map((cost, i) =>
    chosen(action, i)
      .filter((id) => cost.candidates.some((c) => c.id === id))
      .slice(0, cost.maximum),
  );
  return { ...action, costs: lists };
}

/** `body` with the chosen ids under each cost's own field. */
export function withCosts(body: Record<string, unknown>, action: Action): Record<string, unknown> {
  const out = { ...body };
  costsOf(action).forEach((cost, i) => {
    const ids = chosen(action, i);
    if (!ids.length) return;
    const key = cost.key!;
    const before = (out[key] as unknown[] | undefined) ?? [];
    out[key] = key === "optional_costs" ? [...before, { keyword: "Blight", choosing: ids }] : [...before, ...ids];
  });
  return out;
}
