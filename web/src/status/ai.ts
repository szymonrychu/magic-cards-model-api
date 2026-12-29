/** What the page says about the opponent's AI seat, from the reads the old UI
 * makes (`ui/store.js`). */
import { useEffect, useState } from "react";
import * as raw from "../../../ui/store.js";
import type { Board } from "../api/types";
import { config, http } from "../logic/api";
import { noRules } from "../log/sentences";

export type SeatStatus = {
  player?: string;
  state?: string;
  mechanism?: string | null;
  reason?: string | null;
  last_error?: string | null;
  stderr_tail?: string[];
  returncode?: number | null;
  prompt?: string;
  activity?: { seconds?: number | null } | null;
};

const rules = raw as unknown as {
  aiSeatActivityLabel(board: Board, status: SeatStatus): string | null;
  aiStallNotice(board: Board, player: string, status: SeatStatus, unchanged: number): string | null;
  aiSeatLoadingNotice(uid: string, status: SeatStatus | null): { failed: boolean; message: string } | null;
};

const SEATS_MS = 5000;

export const badgeOf = (line: AiLine) => (line.bad ? "!" : (/ for (\d+[sm])/.exec(line.text)?.[1] ?? "..."));

const since = (seconds: number | null | undefined) =>
  typeof seconds === "number" && seconds >= 0 ? ` for ${seconds < 60 ? `${Math.floor(seconds)}s` : `${Math.floor(seconds / 60)}m ${Math.floor(seconds % 60)}s`}` : "";

export type AiLine = {
  text: string;
  bad: boolean;
  /** Who to pass for, when it holds priority and does nothing. */
  passFor?: string;
  /** Behind "Why", or the brief to run it by hand. */
  detail?: string;
  byHand?: boolean;
};

export function aiLine(board: Board, aiUid: string, status: SeatStatus | null, unchanged: number): AiLine | null {
  if (board.winner || board.drawn) return null;
  const player = status?.player || board.players.find((p) => p.username !== board.you)?.username || "AI";
  const detail = status?.last_error || status?.reason || status?.stderr_tail?.join("\n") || "No detail was reported.";
  if (status?.mechanism === "fallback") {
    return { text: `${player}: no agent is running`, bad: true, byHand: true, detail: status.prompt || detail };
  }
  const stall = status && rules.aiStallNotice(board, player, status, unchanged);
  if (stall) {
    const pregame = !!board.pregame;
    return { text: noRules(stall), bad: true, passFor: pregame ? undefined : player, detail };
  }
  const loading = rules.aiSeatLoadingNotice(aiUid, status);
  if (loading) {
    const text = loading.failed ? `${player} could not start: ${loading.message}` : `${player}: ${loading.message}`;
    return { text, bad: loading.failed, detail: loading.failed ? detail : undefined };
  }
  if (!status) return null;
  const doing = rules.aiSeatActivityLabel(board, status);
  if (doing) return { text: `${player}: ${doing}${since(status.activity?.seconds)}`, bad: false };
  const bad = status.state === "error" || status.state === "unreachable" || status.state === "stalled";
  if (bad) return { text: `${player}: ${status.state}`, bad, detail };
  return status.state === "thinking" ? { text: `${player}: thinking${since(unchanged)}`, bad } : null;
}

/** The AI seat's state, polled while the page knows its seat id. */
export function useAiStatus(gameId: string, aiUid: string | null, board: Board) {
  const [status, setStatus] = useState<SeatStatus | null>(null);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!aiUid) return;
    let live = true;
    const read = () =>
      http
        .api<{ seats: { uid?: string | null; ai_seat?: SeatStatus }[] }>("GET", http.withUid(`${config.lobbyBase()}/games/${gameId}/seats`, aiUid))
        .then(({ seats }) => {
          const mine = seats.find((seat) => seat.uid === aiUid)?.ai_seat;
          if (live && mine) setStatus(mine);
        })
        .catch(() => {});
    void read();
    const poll = setInterval(() => void read(), SEATS_MS);
    const tick = setInterval(() => setNow(Date.now()), 1000);
    return () => {
      live = false;
      clearInterval(poll);
      clearInterval(tick);
    };
  }, [gameId, aiUid]);

  // how long the board has looked like this: any progress starts it again
  const key = [board.priority_holder, board.turn_number, board.step, board.stack.length].join("|");
  const [seen, setSeen] = useState({ key, at: now });
  if (seen.key !== key) setSeen({ key, at: now });
  return aiUid ? aiLine(board, aiUid, status, seen.key === key ? Math.max(0, (now - seen.at) / 1000) : 0) : null;
}
