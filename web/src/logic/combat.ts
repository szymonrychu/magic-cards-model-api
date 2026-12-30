import * as raw from "./js/combat.js";
import type { Board, Card } from "../api/types";

/** Attacker (or blocker) id to defender (or attacker) id. */
export type CombatDraft = Record<string, string>;

export const heldBySickness = raw.heldBySickness as (card: { summoning_sick?: boolean | null; keywords?: string[] | null }) => boolean;

export const combat = raw as unknown as {
  attackCandidates(board: Board): Card[];
  blockCandidates(board: Board): Card[];
  defenders(board: Board): Array<{ id: string; label: string }>;
  attackAll(board: Board): CombatDraft;
  toggleAttacker(draft: CombatDraft, cardId: string, defenderId: string): CombatDraft;
  toggleBlock(draft: CombatDraft, blockerId: string, attackerId: string): CombatDraft;
  attackBody(draft: CombatDraft): { attackers: Array<{ card_id: string; defender: string }> };
  blockBody(draft: CombatDraft, player: string): { player: string; blocks: unknown[] };
  blockNumbers(draft: CombatDraft): Record<string, number>;
  attacksAgainstYou(board: Board): Array<{ attacker: string; defender: string }>;
};
