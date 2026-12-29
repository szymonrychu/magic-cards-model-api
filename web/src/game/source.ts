import type { Board, LogPage } from "../api/types";
import { config, http } from "../logic/api";
import type { Ticket } from "./store";

/** What a source of boards writes into. The sink decides whether a read is
 * still good; a source only reports what it read and when it asked. */
export type BoardSink = {
  ticket(): Ticket;
  /** False when the board is stale and was dropped. */
  board(ticket: Ticket, board: Board): boolean;
  /** The server says the board we hold is still current. */
  unchanged(ticket: Ticket): void;
  since(): number;
  log(ticket: Ticket, since: number, page: LogPage): void;
  connection(text: string): void;
  /** False when it was read across a request of ours and was dropped. */
  playable?(ticket: Ticket, playable: Record<string, string[]>): boolean;
};

/** Where boards come from. Today it polls; the event stream replaces it. */
export type BoardSource = {
  /** Reads the board now. Resolves when the board is in the sink. */
  refresh(): Promise<void>;
  start(): void;
  stop(): void;
};

export type SourceFactory = (sink: BoardSink) => BoardSource;

export const POLL_MS = 1200;

export function pollingSource(gameId: string, uid: string | null, interval = POLL_MS): SourceFactory {
  return (sink) => {
    let tag: string | null = null;
    let timer: ReturnType<typeof setInterval> | undefined;
    let polling = false;
    let playableTag: string | null = null;
    /** The seat whose playable cards are still to be read. */
    let due: string | null = null;
    const url = (rest: string) => {
      const path = `${config.apiBase()}/games/${gameId}${rest}`;
      return uid ? http.withUid(path, uid) : path;
    };
    const fail = (error: unknown) => {
      sink.connection(error instanceof http.AuthRequiredError ? "signed out" : `error: ${(error as Error).message}`);
    };

    async function readBoard(ticket: Ticket) {
      // `events`: the number of the newest event this board already shows
      const path = url("");
      const response = await fetch(`${path}${path.includes("?") ? "&" : "?"}include=events`, {
        cache: "no-store",
        headers: tag ? { "If-None-Match": tag } : {},
      });
      if (response.status === 304) return sink.unchanged(ticket);
      if (response.status === 401) {
        http.goToLogin();
        throw new http.AuthRequiredError(401);
      }
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const board = (await response.json()) as Board;
      // Kept only for a board that was published, or the next read would answer
      // "unchanged" for a board nobody holds.
      if (!sink.board(ticket, board)) return;
      tag = response.headers.get("ETag");
      due = board.you ?? null;
    }

    async function readPlayable() {
      const seat = due;
      if (!seat || !uid || !sink.playable) return;
      const ticket = sink.ticket();
      const response = await fetch(url(`/playable?player=${encodeURIComponent(seat)}`), {
        cache: "no-store",
        headers: playableTag ? { "If-None-Match": playableTag } : {},
      });
      if (response.status === 304) due = null;
      if (!response.ok) return;
      const page = (await response.json()) as { playable: Record<string, string[]> };
      if (!sink.playable(ticket, page.playable)) return;
      playableTag = response.headers.get("ETag");
      due = null;
    }

    function read() {
      const ticket = sink.ticket();
      const since = sink.since();
      const log = http
        .api<LogPage>("GET", url(`/log?since=${since}`))
        .then((page) => sink.log(ticket, since, page))
        .catch(fail);
      const board = readBoard(ticket)
        .then(() => sink.connection("ok"))
        .catch(fail);
      // later than the board and never in its way
      void board.then(readPlayable).catch(() => {});
      return { board, log };
    }

    async function poll() {
      if (polling) return;
      polling = true;
      const { board, log } = read();
      await Promise.all([board, log]);
      polling = false;
    }

    return {
      refresh: () => read().board,
      start() {
        void poll();
        timer = setInterval(() => void poll(), interval);
      },
      stop() {
        clearInterval(timer);
      },
    };
  };
}
