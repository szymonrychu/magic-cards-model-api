/** The game's event stream (B3), read with `fetch`. Events drive motion only;
 * the board stays the truth and is still polled, which is also the fallback,
 * and a change of who has priority raises no event. */
import { pollingSource, type SourceFactory } from "../game/source";
import { config, http } from "../logic/api";

export type GameEvent = { number: number; type: string; [key: string]: unknown };

/** The events not yet drawn. */
export function createFeed(limit = 500) {
  let waiting: GameEvent[] = [];
  return {
    push(events: GameEvent[]) {
      waiting = [...waiting, ...events].slice(-limit);
    },
    take(): GameEvent[] {
      const all = waiting;
      waiting = [];
      return all;
    },
  };
}

export type Feed = ReturnType<typeof createFeed>;

export const gameFeed = createFeed();

/** The server sends a blank line every 15 s; silence this long is a dead link. */
const SILENCE_MS = 45_000;
const RETRY_MS = [1000, 2000, 5000, 10_000];

export interface StreamOptions {
  fetcher?: typeof fetch;
  wait?: (ms: number) => Promise<unknown>;
}

/** Reads what is stored once, without telling anyone, then follows from there.
 * Every reconnect asks from the last number seen. */
export function openStream(url: (after: number, follow: boolean) => string, onEvents: (events: GameEvent[]) => void, options: StreamOptions = {}) {
  const fetcher = options.fetcher ?? ((...args: Parameters<typeof fetch>) => fetch(...args));
  const wait = options.wait ?? ((ms: number) => new Promise((done) => setTimeout(done, ms)));
  let last = 0;
  let caughtUp = false;
  let failures = 0;
  let stopped = false;
  let request: AbortController | null = null;

  async function read(follow: boolean) {
    const own = new AbortController();
    request = own;
    let silence = setTimeout(() => own.abort(), SILENCE_MS);
    try {
      const response = await fetcher(url(last, follow), { cache: "no-store", signal: own.signal });
      if (!response.ok || !response.body) throw new Error(`HTTP ${response.status}`);
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let rest = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done || stopped) return;
        clearTimeout(silence);
        silence = setTimeout(() => own.abort(), SILENCE_MS);
        const lines = (rest + value).split("\n");
        rest = lines.pop()!;
        const fresh: GameEvent[] = [];
        for (const line of lines) {
          if (!line) continue;
          const event = JSON.parse(line) as GameEvent;
          if (event.number <= last) continue;
          last = event.number;
          fresh.push(event);
        }
        failures = 0;
        if (follow && fresh.length) onEvents(fresh);
      }
    } finally {
      clearTimeout(silence);
    }
  }

  async function run() {
    while (!stopped) {
      try {
        await read(caughtUp);
        if (stopped) return;
        const first = !caughtUp;
        caughtUp = true;
        failures = 0;
        if (first) continue;
        await wait(RETRY_MS[0]);
      } catch {
        if (stopped) return;
        await wait(RETRY_MS[Math.min(failures++, RETRY_MS.length - 1)]);
      }
    }
  }

  return {
    start() {
      stopped = false;
      void run();
    },
    stop() {
      stopped = true;
      request?.abort();
    },
  };
}

/** Polling, with a read at once whenever the stream says something happened. */
export function eventSource(gameId: string, uid: string | null, feed: Feed = gameFeed, inner: SourceFactory = pollingSource(gameId, uid)): SourceFactory {
  return (sink) => {
    const polling = inner(sink);
    let reading = false;
    let again = false;
    async function nudge() {
      if (reading) {
        again = true;
        return;
      }
      reading = true;
      do {
        again = false;
        await polling.refresh();
      } while (again);
      reading = false;
    }
    const stream = openStream(
      (after, follow) => {
        const path = `${config.apiBase()}/games/${gameId}/events?after=${after}&follow=${follow}`;
        return uid ? http.withUid(path, uid) : path;
      },
      (events) => {
        feed.push(events);
        void nudge();
      },
    );
    return {
      refresh: polling.refresh,
      start() {
        feed.take();
        polling.start();
        stream.start();
      },
      stop() {
        stream.stop();
        polling.stop();
      },
    };
  };
}
