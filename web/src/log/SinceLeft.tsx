import { useState } from "react";
import { Sentence } from "./LogPanel";
import type { LogLine } from "./lines";
import "./log.css";

const key = (gameId: string) => `mcm.seen.${gameId}`;
const SHOWN = 6;

function seenBefore(gameId: string): number {
  try {
    return Number(localStorage.getItem(key(gameId))) || 0;
  } catch {
    return 0;
  }
}

/** What happened since this browser last showed the game. Read once, on the
 * first log that arrives; the position is kept as the game goes on. */
export function SinceLeft({ gameId, lines, lastSeq, show, openLog }: { gameId: string; lines: LogLine[]; lastSeq: number; show(card: string): void; openLog(): void }) {
  const [from] = useState(() => seenBefore(gameId));
  const [upTo, setUpTo] = useState<number | null>(null);
  const [closed, setClosed] = useState(false);
  if (upTo === null && lastSeq > 0) setUpTo(lastSeq);
  if (lastSeq > 0 && document.visibilityState === "visible") {
    try {
      localStorage.setItem(key(gameId), String(lastSeq));
    } catch {
      // for this page only
    }
  }
  const missed = from && upTo ? lines.filter((l) => l.seq > from && l.seq <= upTo && !l.quiet && l.parts.length) : [];
  if (closed || !missed.length) return null;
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
