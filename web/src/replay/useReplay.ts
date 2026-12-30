/** One finished game to step through: the review, its steps and messages, the
 * transport of `logic/js/replay_model.js`, and the exact boards as they are reached. */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Board } from "../api/types";
import { resolveSeat } from "../game/seats";
import { config, http } from "../logic/api";
import { sentences, type LedgerRow } from "../log/sentences";
import { replay, type Transport } from "../logic/replay";
import { keyMoments, turnMarks } from "./moments";

/** Milliseconds between two steps, by the speed's name; the first is the default. */
export const SPEEDS = [
  ["1x", 2000],
  ["2x", 1000],
  ["4x", 500],
  ["0.5x", 4000],
] as const;

export type Row = { seq: number; action: string; turn?: number; step?: string; active_player?: string; detail?: Record<string, unknown>; snapshot?: Snapshot };
export type Snapshot = {
  life?: Record<string, number>;
  pools?: Record<string, Record<string, number>>;
  battlefield?: string[];
  hands?: Record<string, string[]>;
  stack?: { name?: string; controller?: string; targets?: string[] }[];
  graveyards?: Record<string, string[]>;
  exile?: string[];
  combat?: string[];
};
export type Review = {
  players: string[];
  viewer?: string | null;
  winner?: string | null;
  drawn?: boolean | null;
  reconstructed?: boolean;
  unloadable?: string | null;
  exact_frames?: number[];
  entries: Row[];
};
export type Step = { seq: number; entry: Row; label: string; actor: string | null; refused: boolean };
export type Message = { seq: number; kind: string; actor: string | null; title: string; text: string; stepIndex: number };

type Loaded = { review: Review; uid: string | null } | { error: string; status?: number } | null;
/** A frame: the board, or null when the server has none to give. */
const REST_MS = 150;
const RETRY_MS = 1500;
type Frames = ReadonlyMap<number, Board | null>;
type Clocked = Transport & { lastAt: number };

function useReview(gameId: string): Loaded {
  const [loaded, setLoaded] = useState<Loaded>(null);
  useEffect(() => {
    let gone = false;
    void resolveSeat(localStorage, gameId).then(async ({ uid }) => {
      const path = `${config.apiBase()}/games/${gameId}/review?boards=false`;
      try {
        const review = await http.api<Review>("GET", uid ? http.withUid(path, uid) : path);
        if (!gone) setLoaded({ review, uid });
      } catch (error) {
        if (!gone) setLoaded({ error: (error as Error).message, status: (error as { status?: number }).status });
      }
    });
    return () => {
      gone = true;
    };
  }, [gameId]);
  return loaded;
}

export function useReplay(gameId: string) {
  const loaded = useReview(gameId);
  const review = loaded && "review" in loaded ? loaded.review : null;
  const uid = loaded && "review" in loaded ? loaded.uid : null;

  const model = useMemo(() => {
    if (!review) return null;
    const json = review as unknown as Record<string, unknown>;
    const steps = replay.replaySteps(json) as unknown as Step[];
    const messages = replay.logMessages(json, steps as unknown as Record<string, unknown>[]);
    return {
      review,
      steps,
      messages,
      you: replay.perspective(json),
      lines: sentences([...review.entries].sort((a, b) => a.seq - b.seq) as LedgerRow[], replay.perspective(json)),
      exact: new Set(review.exact_frames ?? []),
      turnStarts: turnMarks(steps as never),
      moments: keyMoments(review.entries, steps as never),
    };
  }, [review]);

  const [speed, setSpeed] = useState(0);
  const [held, setTransport] = useState<Transport | null>(null);
  const count = model?.steps.length ?? 0;
  if (model && !held) setTransport(replay.createTransport({ count, intervalMs: SPEEDS[0][1], now: 0 }));
  const transport = held ?? { index: 0, playing: false, count };
  const index = transport.index;

  const act = useCallback((change: (t: Transport, now: number) => Transport) => {
    setTransport((t) => t && change(t, Date.now()));
  }, []);

  useEffect(() => {
    if (!transport.playing) return;
    // the clock of a new transport starts with its first tick, not with the review
    const timer = setInterval(() => act((t, now) => ((t as Clocked).lastAt ? replay.tick(t, now) : ({ ...t, lastAt: now } as Transport))), 100);
    return () => clearInterval(timer);
  }, [transport.playing, act]);

  const [frames, setFrames] = useState<Frames>(new Map());
  const asked = useRef(new Set<number>());
  /** Counts the reads that failed and are to be tried again. */
  const [failed, setFailed] = useState(0);
  useEffect(() => {
    if (!model) return;
    function ask() {
      // this step, and the next one so that stepping seldom waits
      for (const step of model!.steps.slice(index, index + 2)) {
        const seq = step.seq;
        if (!model!.exact.has(seq) || asked.current.has(seq)) continue;
        asked.current.add(seq);
        const path = `${config.apiBase()}/games/${gameId}/review/frames/${seq}`;
        http
          .api<Board>("GET", uid ? http.withUid(path, uid) : path)
          .then((board) => setFrames((now) => new Map(now).set(seq, board)))
          .catch((error: { status?: number }) => {
            // only these say there is no board; anything else is the network's
            if (error.status === 404 || error.status === 409) return setFrames((now) => new Map(now).set(seq, null));
            asked.current.delete(seq);
            setTimeout(() => setFailed((n) => n + 1), RETRY_MS);
          });
      }
    }
    // not for every step a dragged slider runs over
    const rested = setTimeout(ask, REST_MS);
    return () => clearTimeout(rested);
  }, [model, index, gameId, uid, failed]);

  // the last exact board stays up while the next one is on its way
  const step = model?.steps[index] ?? null;
  const exact = !!step && !!model?.exact.has(step.seq) && frames.get(step.seq) !== null;
  const arrived = step && exact ? frames.get(step.seq) : undefined;
  const [last, setLast] = useState<Board | null>(null);
  if (arrived && arrived !== last) setLast(arrived);

  return {
    error: loaded && "error" in loaded ? loaded : null,
    model,
    step,
    transport,
    board: exact ? (arrived ?? last) : null,
    text: !!step && !exact,
    /** The board shown is still that of an earlier step. */
    loading: exact && !arrived,
    act,
    speed: SPEEDS[speed][0],
    nextSpeed() {
      const next = (speed + 1) % SPEEDS.length;
      setSpeed(next);
      act((t, now) => ({ ...t, intervalMs: SPEEDS[next][1], lastAt: now }) as Transport);
    },
  };
}
