// Attacking (CR 508) and blocking (CR 509) view models. The engine still
// decides what is legal - `actions/attack` and `actions/declare-blockers`
// refuse anything CR 508.1a/CR 509.1a would - so these are just candidate
// lists and draft-toggling for the screen; nothing here enforces a rule.

// While this seat decides for another player (CR 723.5), "your creatures"
// and "you are attacked" are that player's: `actingAs` (`control.js`).

import { actingAs } from "./control.js";

/** Whether summoning sickness stops this card attacking or using {T}: the
 * view's flag does not look at haste (CR 702.10b). */
export function heldBySickness(card) {
  return !!card.summoning_sick && !(card.keywords || []).some((k) => /^haste$/i.test(k));
}

export function attackCandidates(state) {
  const acting = actingAs(state);
  return (state.battlefield || []).filter(
    (c) =>
      c.controller === acting &&
      !c.tapped &&
      !heldBySickness(c) &&
      /creature/i.test(c.type_line || "")
  );
}

export function opponentOf(state) {
  return (state.players || []).map((p) => p.username).find((u) => u !== state.you) || null;
}

export function defenders(state) {
  const acting = actingAs(state);
  const opponent = (state.players || []).map((p) => p.username).find((u) => u !== acting) || null;
  const list = opponent ? [{ id: opponent, label: opponent }] : [];
  for (const c of state.battlefield || []) {
    if (c.controller !== acting && /planeswalker|battle/i.test(c.type_line || "")) {
      list.push({ id: c.id, label: c.name });
    }
  }
  return list;
}

export function toggleAttacker(draft, cardId, defenderId) {
  const next = { ...draft };
  if (next[cardId] === defenderId) delete next[cardId];
  else next[cardId] = defenderId;
  return next;
}

/** Every candidate without defender attacks the opponent, never a planeswalker. */
export function attackAll(state) {
  const [opponent] = defenders(state);
  if (!opponent) return {};
  const able = attackCandidates(state).filter(
    (c) => !(c.keywords || []).some((k) => String(k).toLowerCase() === "defender")
  );
  return Object.fromEntries(able.map((c) => [c.id, opponent.id]));
}

export function attackBody(draft) {
  return { attackers: Object.entries(draft).map(([card_id, defender]) => ({ card_id, defender })) };
}

export function attacksAgainstYou(state) {
  const acting = actingAs(state);
  return ((state.combat && state.combat.attacks) || []).filter(
    (a) =>
      a.defender === acting ||
      (state.battlefield || []).some((c) => c.id === a.defender && c.controller === acting)
  );
}

export function blockCandidates(state) {
  const acting = actingAs(state);
  return (state.battlefield || []).filter(
    (c) => c.controller === acting && !c.tapped && /creature/i.test(c.type_line || "")
  );
}

export function toggleBlock(draft, blockerId, attackerId) {
  const next = { ...draft };
  if (next[blockerId] === attackerId) delete next[blockerId];
  else next[blockerId] = attackerId;
  return next;
}

/** `{cardId: number}` for a block draft: an attacker and its blockers share one. */
export function blockNumbers(draft) {
  const numbers = {};
  const attackers = new Map();
  for (const [blocker, attacker] of Object.entries(draft || {})) {
    if (!attackers.has(attacker)) attackers.set(attacker, attackers.size + 1);
    numbers[blocker] = numbers[attacker] = attackers.get(attacker);
  }
  return numbers;
}

export function blockBody(draft, you) {
  return {
    player: you,
    blocks: Object.entries(draft).map(([blocker, blocked]) => ({ blocker, blocked })),
  };
}
