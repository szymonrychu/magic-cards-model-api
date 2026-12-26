// Attacking (CR 508) and blocking (CR 509) view models. The engine still
// decides what is legal - `actions/attack` and `actions/declare-blockers`
// refuse anything CR 508.1a/CR 509.1a would - so these are just candidate
// lists and draft-toggling for the screen; nothing here enforces a rule.

// While this seat decides for another player (CR 723.5), "your creatures"
// and "you are attacked" are that player's: `actingAs` (`control.js`).

import { actingAs } from "./control.js";

export function attackCandidates(state) {
  const acting = actingAs(state);
  return (state.battlefield || []).filter(
    (c) =>
      c.controller === acting &&
      !c.tapped &&
      !c.summoning_sick &&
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

/** `draft` without the entries the standing declaration could never accept: a
 * creature that has left the battlefield, or one aimed at something that is not
 * a defender (attacking) or an attacker (blocking). There is nothing left to
 * click such an entry off with, and it would have the confirm refused for good. */
export function liveDraft(draft, state) {
  const blocking = state.pending_decision && state.pending_decision.kind === "declare_blockers";
  const targets = new Set(
    blocking ? attacksAgainstYou(state).map((a) => a.attacker) : defenders(state).map((d) => d.id)
  );
  const present = new Set((state.battlefield || []).map((c) => c.id));
  return Object.fromEntries(Object.entries(draft).filter(([id, target]) => present.has(id) && targets.has(target)));
}

export function toggleBlock(draft, blockerId, attackerId) {
  const next = { ...draft };
  if (next[blockerId] === attackerId) delete next[blockerId];
  else next[blockerId] = attackerId;
  return next;
}

export function blockBody(draft, you) {
  return {
    player: you,
    blocks: Object.entries(draft).map(([blocker, blocked]) => ({ blocker, blocked })),
  };
}
