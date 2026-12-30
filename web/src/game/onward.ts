/** Where the main button goes: the server's run "until something happens" stops
 * at the next ticked step, so the label names that step. Pure. */
import type { Board } from "../api/types";
import { stepName } from "../board/PhaseStrip";
import { priority } from "../logic/priority";
import { heldBySickness } from "../logic/combat";

const WORDS: Record<string, string> = {
  declare_blockers: "blocks",
  first_strike_damage: "damage",
  combat_damage: "damage",
  end_of_combat: "end combat",
};

export type OnwardSettings = {
  stops: Partial<Record<string, string>>;
  askAttackers: boolean;
  once: readonly { step?: string | null; side?: string | null }[];
  /** The server may run past a ticked step while there is nothing to do. */
  skipIdle?: boolean;
};

export function onward(board: Board, { stops, askAttackers, once, skipIdle }: OnwardSettings): string {
  const mine = board.active_player === board.you;
  const at = (step: string) => priority.STEPS.indexOf(step);
  const now = at(priority.stepPosition(board));
  const attacks = board.combat?.attacks?.length ?? 0;
  const firstStrike = board.battlefield.some((c) => (c.keywords ?? []).some((k) => /(first|double).strike/i.test(k)));
  /** A creature of `player` that could attack: this turn, or after it untaps. */
  const attacker = (player: string | null | undefined, today: boolean) =>
    board.battlefield.some(
      (c) =>
        c.controller === player &&
        /\bCreature\b/i.test(c.type_line ?? "") &&
        !(c.keywords ?? []).some((k) => /^defender$/i.test(k)) &&
        !(today && (c.tapped || heldBySickness(c))),
    );

  /** `ticks` false: only what the run stops at whatever is skipped. */
  const stopsAt = (step: string, ours: boolean, today: boolean, ticks = true) => {
    if (step === "untap" || step === "cleanup") return false;
    // the first turn of a game has no draw
    if (step === "draw" && today && board.turns_taken === 1) return false;
    const side = ours ? "mine" : "theirs";
    const ticked =
      (ticks && (stops[step] === side || stops[step] === "both")) ||
      once.some((s) => s.step === step && (s.side === side || s.side === "both"));
    if (step === "declare_blockers" || step === "first_strike_damage" || step === "combat_damage") {
      const declared = today && now >= at("declare_attackers");
      // before we declare, the run stops at the attack or declares none
      const fight = declared ? attacks > 0 : !ours && attacker(board.active_player, today);
      if (!fight || (step === "first_strike_damage" && !firstStrike)) return false;
      // an attack on us stops at the blocks, ticked or not
      return ticked || (step === "declare_blockers" && declared && !ours);
    }
    // the question about our own attack
    if (step === "declare_attackers" && ours && askAttackers && attacker(board.you, today)) return true;
    return ticked;
  };

  const words = (step: string) => WORDS[step] ?? stepName(step).toLowerCase();
  const next = priority.STEPS.slice(now + 1).find((step) => stopsAt(step, mine, true));
  if (next) return skipIdle && !stopsAt(next, mine, true, false) ? "Next stop" : `To ${words(next)}`;
  if (mine) return "End turn";
  // with no tick of our own that is sure to come, the run ends as our turn begins
  const ticked = priority.STEPS.some(
    (step) =>
      !["declare_blockers", "first_strike_damage", "combat_damage"].includes(step) &&
      (stops[step] === "mine" || stops[step] === "both" || once.some((s) => s.step === step && (s.side === "mine" || s.side === "both"))),
  );
  if (!ticked) return "Next turn";
  const ours = priority.STEPS.find((step) => stopsAt(step, true, false));
  return ours ? `To my ${words(ours)}` : "Next turn";
}
