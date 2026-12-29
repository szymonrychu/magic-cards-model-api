// The stack, newest on top. It folds, and moves out of the way of the cards it
// is about (`usePlacement`). Actions that need passing on the server (F7) plug
// into `rowActions` (stop before this, always yield, yes, no) and
// `footerActions` (pass until the stack is empty, stop on anything).
import { useCallback, useRef, useState, type ReactNode } from "react";
import { aimOf, arrowSpecs, pointedAt } from "../arrows/specs";
import { pressGuard } from "../game/press";
import { marksOf } from "../play/marks";
import type { SlotProps } from "../play/slots";
import { usePlacement } from "./usePlacement";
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
  const ref = useRef<HTMLElement | null>(null);
  const hold = useCallback((element: HTMLElement | null) => {
    ref.current = element;
  }, []);
  const [folded, setFolded] = useState(false);
  const stacked = board.stack.map((o) => o.id).join();
  // opened by a tap, until the stack changes
  const [openedFor, setOpenedFor] = useState<string | null>(null);
  const opened = openedFor === stacked;
  const [guard] = useState(pressGuard);
  const you = board.you ?? "";
  // the server sends it top first
  const objects = board.stack;
  const marks = marksOf(board, state);
  const main = controller.main();
  const passes = main?.run === "pass";
  const keep = controller.passing.keepPriority();
  const aim = aimOf(board, state);
  const clear = [
    ...pointedAt(arrowSpecs(board, state)),
    ...board.stack.flatMap((o) => ("source" in o && o.source?.id ? [o.source.id] : [])),
    ...(board.combat.attacks ?? []).map((a) => a.attacker),
    ...(aim ? aim.legal : []),
    ...(aim && "card" in aim.from ? [aim.from.card] : []),
  ];
  usePlacement(ref, clear, opened, folded);

  if (folded) {
    return (
      <button type="button" ref={hold} className="stack-panel stack-folded" data-testid="stack-panel" data-stack-folded onClick={() => setFolded(false)}>
        <b>Stack ({objects.length}): show</b>
        <span>{objects[0]?.name}</span>
      </button>
    );
  }
  /** Put away by itself for want of room: a tap opens it. */
  const small = () => !!ref.current?.dataset.form && ref.current.dataset.form !== "full";
  return (
    <section ref={hold} className={`stack-panel${opened ? " is-opened" : ""}`} data-testid="stack-panel" aria-label="The stack">
      <header data-stack-head onClick={() => small() && setOpenedFor(stacked)}>
        <b>Stack ({objects.length})</b>
        <button
          type="button"
          data-testid="stack-fold"
          onClick={(event) => {
            event.stopPropagation();
            if (opened) setOpenedFor(null);
            else if (small()) setOpenedFor(stacked);
            else setFolded(true);
          }}
        >
          <span className="when-full">Fold</span>
          <span className="when-small">Open</span>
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
                // a row that can be chosen is chosen, whatever the panel's size
                onClick={() => (small() && !state.action && marks[object.id!] !== "candidate" ? setOpenedFor(stacked) : controller.tapTarget(object.id!))}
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
          <button
            type="button"
            data-testid="resolve-next"
            disabled={state.busy > 0}
            // a press that began under another top object passes nothing
            onPointerDown={() => guard.press(main.meaning)}
            onPointerCancel={guard.drop}
            onKeyDown={guard.drop}
            onClick={() => guard.accept(main.meaning) && void controller.pass()}
          >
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
