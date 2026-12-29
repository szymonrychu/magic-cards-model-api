// The stack, newest on top. It folds. Actions that need passing on the server
// (F7) plug into `rowActions` (stop before this, always yield, yes, no) and
// `footerActions` (pass until the stack is empty, stop on anything).
import { useState, type ReactNode } from "react";
import type { SlotProps } from "../play/slots";
import { marksOf } from "../play/marks";
import { facts, picture, targetWords, textOf, whose, type StackObject } from "./words";
import "./stack.css";

export interface StackPanelProps extends SlotProps {
  rowActions?: (object: StackObject) => ReactNode;
  footerActions?: ReactNode;
}

function Art({ src }: { src: string | null }) {
  const [failed, setFailed] = useState<string | null>(null);
  return src && src !== failed ? <img className="stack-art" src={src} alt="" draggable={false} onError={() => setFailed(src)} /> : <span className="stack-art" />;
}

export function StackPanel({ controller, board, state, rowActions, footerActions }: StackPanelProps) {
  const [folded, setFolded] = useState(false);
  const you = board.you ?? "";
  const objects = [...board.stack].reverse();
  const marks = marksOf(board, state);
  const passes = controller.main()?.run === "pass";
  const keep = controller.passing.keepPriority();
  if (folded) {
    return (
      <button type="button" className="stack-panel stack-folded" data-testid="stack-panel" data-stack-folded onClick={() => setFolded(false)}>
        <b>Stack ({objects.length}): show</b>
        <span>{objects[0]?.name}</span>
      </button>
    );
  }
  return (
    <section className="stack-panel" data-testid="stack-panel" aria-label="The stack">
      <header>
        <b>Stack ({objects.length})</b>
        <button type="button" data-testid="stack-fold" onClick={() => setFolded(true)}>
          Fold
        </button>
      </header>
      <ol data-testid="stack-row" aria-label="Stack, newest first">
        {objects.map((object) => {
          const mine = object.controller === you;
          const targets = targetWords(object, you);
          const extra = facts(object);
          return (
            <li key={object.id}>
              <button
                type="button"
                className={`stack-object ${mine ? "mine" : "theirs"}${marks[object.id!] ? ` is-${marks[object.id!]}` : ""}`}
                data-card-id={object.id}
                data-stack-row={object.id}
                onClick={() => controller.tapTarget(object.id!)}
              >
                <Art src={picture(object, board, "art_crop")} />
                <span className="stack-words">
                  <b>{object.name}</b>
                  <span className="stack-whose">{whose(object, you)}</span>
                  {targets.length > 0 && <span className="stack-targets">to {targets.join(", ")}</span>}
                  {extra.length > 0 && <span className="stack-facts">{extra.join(" - ")}</span>}
                  <span className="stack-text">{textOf(object)}</span>
                </span>
              </button>
              {rowActions?.(object)}
            </li>
          );
        })}
      </ol>
      <footer>
        {passes && (
          <button type="button" data-testid="resolve-next" onClick={() => void controller.pass()}>
            Resolve next
          </button>
        )}
        <button type="button" data-testid="stack-keep" aria-pressed={keep} onClick={() => controller.passing.setKeepPriority(!keep)}>
          Keep priority: {keep ? "on" : "off"}
        </button>
        {footerActions}
      </footer>
    </section>
  );
}
