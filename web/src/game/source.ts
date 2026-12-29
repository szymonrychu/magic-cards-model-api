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
    const url = (rest: string) => {
      const path = `${config.apiBase()}/games/${gameId}${rest}`;
      return uid ? http.withUid(path, uid) : path;
    };
    const fail = (error: unknown) => {
      sink.connection(error instanceof http.AuthRequiredError ? "signed out" : `error: ${(error as Error).message}`);
    };

    async function readBoard(ticket: Ticket) {
      const response = await fetch(url(""), {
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
      if (sink.board(ticket, board)) tag = response.headers.get("ETag");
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
