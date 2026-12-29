import { useEffect, useState } from "react";
import { Sentence } from "./LogPanel";
import type { LogLine } from "./lines";
import "./log.css";

const key = (gameId: string) => `mcm.seen.${gameId}`;
const SHOWN = 6;
/** Longer than this out of sight is having left. */
const AWAY_MS = 60_000;
/** How long after a return its first log may take. */
const BACK_MS = 10_000;

function seenBefore(gameId: string): number {
  try {
    return Number(localStorage.getItem(key(gameId))) || 0;
  } catch {
    return 0;
  }
}

/** What happened since this browser last showed the game: on the first log of
 * the page, and again after a return. The position is kept as the game goes on. */
export function SinceLeft({ gameId, lines, lastSeq, show, openLog }: { gameId: string; lines: LogLine[]; lastSeq: number; show(card: string): void; openLog(): void }) {
  const [since, setSince] = useState(() => ({ from: seenBefore(gameId), after: 0 }));
  const [upTo, setUpTo] = useState<number | null>(null);
  const [closed, setClosed] = useState(false);
  useEffect(() => {
    let left: { at: number; from: number } | null = null;
    let tooLate: ReturnType<typeof setTimeout> | undefined;
    // the first log ends the waiting by itself; so do time and a press of our own
    const settle = () => {
      stopWaiting();
      setSince((now) => ({ ...now, after: Infinity }));
    };
    const stopWaiting = () => {
      clearTimeout(tooLate);
      removeEventListener("pointerdown", settle, true);
      removeEventListener("keydown", settle, true);
    };
    const changed = () => {
      if (document.visibilityState !== "visible") {
        left = { at: Date.now(), from: seenBefore(gameId) };
      } else if (left && Date.now() - left.at > AWAY_MS) {
        setSince({ from: left.from, after: left.from });
        stopWaiting();
        tooLate = setTimeout(settle, BACK_MS);
        addEventListener("pointerdown", settle, true);
        addEventListener("keydown", settle, true);
        setUpTo(null);
        setClosed(false);
      }
    };
    document.addEventListener("visibilitychange", changed);
    return () => {
      stopWaiting();
      document.removeEventListener("visibilitychange", changed);
    };
  }, [gameId]);
  const from = since.from;
  if (upTo === null && lastSeq > since.after) setUpTo(lastSeq);
  if (lastSeq > 0 && document.visibilityState === "visible") {
    try {
      localStorage.setItem(key(gameId), String(lastSeq));
    } catch {
      // for this page only
    }
  }
  const missed = from && upTo ? lines.filter((l) => l.seq > from && l.seq <= upTo && !l.quiet && l.parts.length) : [];
  const open = !closed && missed.length > 0;
  // Esc closes this and nothing under it, unless a card lies over it
  useEffect(() => {
    if (!open) return;
    const down = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || document.querySelector(".big-preview")) return;
      event.stopImmediatePropagation();
      setClosed(true);
    };
    addEventListener("keydown", down, true);
    return () => removeEventListener("keydown", down, true);
  }, [open]);
  if (!open) return null;
  return (
    <div className="since-left" role="dialog" aria-label="Since you left" data-testid="since-left">
      <h2>Since you left</h2>
      {missed.length > SHOWN && <p>{missed.length - SHOWN} earlier in the log.</p>}
      <ul>
        {missed.slice(-SHOWN).map((line) => (
          <li key={line.seq}>
            <Sentence line={line} show={show} />
          </li>
        ))}
      </ul>
      <div className="since-actions">
        <button type="button" onClick={() => (setClosed(true), openLog())}>
          Open log
        </button>
        <button type="button" onClick={() => setClosed(true)}>
          Close
        </button>
      </div>
    </div>
  );
}
