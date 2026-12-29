/** What the page says about the server's passing. */
import type { PassingView } from "../api/schema.gen";
import type { Board } from "../api/types";
import { stepName } from "../board/PhaseStrip";

const UNTIL: Record<string, string> = {
  something: "until something happens",
  end_of_turn: "until end of turn",
  my_turn: "until your next turn",
  stack_empty: "until the stack is empty",
  step: "until the chosen step",
};

export function passingLines(view: PassingView, board: Board): string[] {
  const lines: string[] = [];
  if (view.run) lines.push(`Passing ${UNTIL[view.run.until] ?? view.run.until}`);
  for (const stop of view.one_time_stops) {
    if (stop.object_id) {
      const object = board.stack.find((o) => o.id === stop.object_id);
      if (object) lines.push(`Stop before ${object.name}`);
    } else if (stop.step) {
      const side = stop.side === "mine" ? " of your turn" : stop.side === "theirs" ? " of their turn" : "";
      lines.push(`Stop once at ${stepName(stop.step).toLowerCase()}${side}`);
    }
  }
  if (!view.run && view.stopped_because) lines.push(`Stopped: ${view.stopped_because}`);
  return lines;
}
