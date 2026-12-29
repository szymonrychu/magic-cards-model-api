import type { Board } from "../api/types";
import type { Rect } from "../board/layout";
import type { ServerPassing } from "./server";
import { passingLines } from "./words";

/** The run, the one-time stops and why passing stopped, over the opponent's
 * card backs. It takes no tap and hides no number. */
export function PassStatus({ passing, board, area }: { passing: ServerPassing; board: Board; area: Rect }) {
  const view = passing.view();
  const lines = view ? passingLines(view, board) : [];
  if (!lines.length) return null;
  return (
    <p className="pass-status" data-testid="pass-status" role="status" style={{ left: area.x, top: area.y, maxWidth: area.w, minHeight: area.h }}>
      {lines.join(" - ")}
    </p>
  );
}
