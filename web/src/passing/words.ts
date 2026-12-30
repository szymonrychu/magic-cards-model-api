/** What the page says about the server's passing. The server sends its reason as
 * a short fixed phrase; the sentence is written here. */
import type { PassingView } from "../api/schema.gen";
import type { Board } from "../api/types";

const UNTIL: Record<string, string> = {
  something: "until something happens",
  end_of_turn: "until end of turn",
  yield_turn: "through this turn",
  my_turn: "until your next turn",
  stack_empty: "until the stack is empty",
};

const STEPS: Record<string, string> = {
  upkeep: "upkeep",
  draw: "draw step",
  precombat_main: "first main phase",
  beginning_of_combat: "start of combat",
  declare_attackers: "attack",
  declare_blockers: "blocks",
  first_strike_damage: "first strike damage",
  combat_damage: "combat damage",
  end_of_combat: "end of combat",
  postcombat_main: "second main phase",
  end_step: "end step",
};

const stepWords = (step: string) => STEPS[step.replaceAll(" ", "_")] ?? step.replaceAll("_", " ");

const whose = (side: string | null | undefined) => (side === "mine" ? "your " : side === "theirs" ? "their " : "");

function stopped(reason: string, board: Board): string {
  const at = /^stop at (your |their )?(.+)$/.exec(reason);
  if (at) return `Stopped at ${at[1] ?? "the "}${stepWords(at[2])}`;
  // the stack is sent top first
  const top = board.stack[0]?.name;
  if (top && reason === "the object you stopped before is about to resolve") return `Stopped: ${top} resolves next`;
  if (top && reason === "something new is on the stack") return `Stopped: ${top} on stack`;
  if (reason === "a decision is pending") return "Stopped: your choice";
  return `Stopped: ${reason}`;
}

const TURNS: Record<string, string> = { mine: "your turn", theirs: "their turn", both: "both turns", off: "off" };

/** What a tap on a step's icon has just set. */
export const stopSet = (step: string, side: string) => `Stop at ${stepWords(step)}: ${TURNS[side]}`;

export function passingLines(view: PassingView, board: Board): string[] {
  const lines: string[] = [];
  // a run to a step has its stop last
  const target = view.run?.until === "step" ? view.one_time_stops.filter((s) => s.step).at(-1) : undefined;
  if (target?.step) lines.push(`Passing until ${whose(target.side)}${stepWords(target.step)}`);
  else if (view.run) lines.push(`Passing ${UNTIL[view.run.until] ?? "until the chosen step"}`);
  for (const stop of view.one_time_stops) {
    if (stop === target) continue;
    if (stop.object_id) {
      const object = board.stack.find((o) => o.id === stop.object_id);
      if (object) lines.push(`Stop before ${object.name}`);
    } else if (stop.step) {
      lines.push(`Stop once at ${whose(stop.side) || "the "}${stepWords(stop.step)}`);
    }
  }
  if (!view.run && view.stopped_because) lines.push(stopped(view.stopped_because, board));
  return lines;
}
