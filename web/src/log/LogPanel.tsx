import { useEffect, useRef } from "react";
import type { LogLine } from "./lines";
import { shortName } from "./sentences";
import "./log.css";

export function Sentence({ line, show }: { line: LogLine; show(card: string): void }) {
  return (
    <>
      {line.parts.map((part, i) =>
        typeof part === "string" ? (
          <span key={i}>{part}</span>
        ) : (
          <button key={i} type="button" className="log-card" onClick={() => show(part.card)}>
            {shortName(part.card)}
          </button>
        ),
      )}
    </>
  );
}

export function LogPanel({ lines, show, close }: { lines: LogLine[]; show(card: string): void; close(): void }) {
  const list = useRef<HTMLOListElement>(null);
  // bare passes are not worth a line each
  const read = lines.filter((line) => !line.quiet && line.parts.length);
  const last = read.at(-1)?.seq;
  useEffect(() => {
    if (list.current) list.current.scrollTop = list.current.scrollHeight;
  }, [last]);
  return (
    <section className="log-panel" data-testid="log-panel" aria-label="Game log">
      <header>
        <h2>Log</h2>
        <button type="button" onClick={close}>
          Close
        </button>
      </header>
      {read.length === 0 && <p>Nothing to read yet.</p>}
      <ol ref={list}>
        {read.map((line) => (
          <li key={line.seq}>
            <Sentence line={line} show={show} />
            {line.reason && <small>{line.reason}</small>}
          </li>
        ))}
      </ol>
    </section>
  );
}
