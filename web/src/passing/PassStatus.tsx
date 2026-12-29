import { useEffect, useState } from "react";
import type { Board } from "../api/types";
import type { Rect } from "../board/layout";
import type { ServerPassing } from "./server";
import { passingLines } from "./words";

const NOTICE_MS = 4000;

export interface Notice {
  id: number;
  text: string;
}

/** The one message of the page: a lost connection, else what was just refused or
 * done, else the run, a one-time stop or why passing stopped. It takes no tap
 * and lies where the opponent's card backs are, over no card of the game. */
export function PassStatus({ passing, board, area, notices, connection }: { passing: ServerPassing | null; board: Board; area: Rect; notices: Notice[]; connection: string }) {
  const view = passing?.view() ?? null;
  // Why it stopped is news where it stopped: gone once the game moves on.
  const reason = view?.stopped_because ?? null;
  const here = [board.turn_number, board.active_player, board.step, board.stack[0]?.id].join("|");
  const [stopped, setStopped] = useState({ reason, here });
  if (stopped.reason !== reason) setStopped({ reason, here });
  const old = stopped.reason === reason && stopped.here !== here;
  const [gone, setGone] = useState(0);
  const last = notices.at(-1);
  useEffect(() => {
    const timer = setTimeout(() => setGone(last?.id ?? 0), NOTICE_MS);
    return () => clearTimeout(timer);
  }, [last?.id]);
  const lines = view ? passingLines(old ? { ...view, stopped_because: null } : view, board) : [];
  const lost = connection !== "ok" && connection !== "idle";
  const notice = last && last.id > gone ? last.text : null;
  // a run says where it goes; without one the newest news is the last line
  const text = lost ? connection : (notice ?? (view?.run ? lines[0] : lines.at(-1)));
  if (!text) return null;
  return (
    <p
      className="pass-status"
      data-testid={lost ? "connection" : notice ? "toast" : "pass-status"}
      role="status"
      style={{ left: area.x, top: area.y, width: area.w, minHeight: area.h }}
    >
      <span>{text}</span>
    </p>
  );
}
