import { useState } from "react";
import type { Board } from "../api/types";
import type { Rect } from "../board/layout";
import type { ServerPassing } from "./server";
import { passingLines } from "./words";

/** The run, the one-time stops and why passing stopped, over the opponent's
 * card backs. It takes no tap and hides no number. */
export function PassStatus({ passing, board, area }: { passing: ServerPassing; board: Board; area: Rect }) {
  const view = passing.view();
  // Why it stopped is news where it stopped: gone once the game moves on.
  const reason = view?.stopped_because ?? null;
  const here = [board.turn_number, board.active_player, board.step, board.stack[0]?.id].join("|");
  const [stopped, setStopped] = useState({ reason, here });
  if (stopped.reason !== reason) setStopped({ reason, here });
  const old = stopped.reason === reason && stopped.here !== here;
  const lines = view ? passingLines(old ? { ...view, stopped_because: null } : view, board) : [];
  if (!lines.length) return null;
  return (
    <p className="pass-status" data-testid="pass-status" role="status" style={{ left: area.x, top: area.y, maxWidth: area.w, minHeight: area.h }}>
      <span>{lines.join(" - ")}</span>
    </p>
  );
}
