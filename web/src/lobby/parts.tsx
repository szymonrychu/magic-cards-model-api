import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { DeckValidation } from "../api/schema.gen";
import { coverUrl } from "./api";
import { problemText, type DeckEntry } from "./model";

export const COLOR_NAMES: Record<string, string> = { W: "White", U: "Blue", B: "Black", R: "Red", G: "Green", C: "Colourless" };

export function Pips({ colors }: { colors: string[] }) {
  const list = colors.length ? colors : ["C"];
  return (
    <span className="lb-pips" aria-label={list.map((c) => COLOR_NAMES[c]).join(", ")} role="img">
      {list.map((c) => (
        <i key={c} className={`lb-pip lb-${c}`}>
          {c}
        </i>
      ))}
    </span>
  );
}

/** The cover card's art, over the deck's colours where there is no picture. */
export function Cover({ deck, className = "" }: { deck: DeckEntry; className?: string }) {
  const [failed, setFailed] = useState("");
  const url = deck.cover ? coverUrl(deck.cover) : null;
  const colors = deck.colors.length ? deck.colors : ["C"];
  return (
    <span className={`lb-cover ${className}`} data-colors={colors.join("")}>
      <span className={`lb-wash lb-${colors[0]}`} />
      <span className={`lb-wash lb-wash2 lb-${colors[colors.length - 1]}`} />
      {url && url !== failed && <img src={url} alt="" onError={() => setFailed(url)} />}
    </span>
  );
}

/** Problems, warnings and partly supported cards of one checked list. */
export function Checks({ check, error, fold }: { check?: DeckValidation; error?: string; fold: boolean }) {
  if (error) return <p className="lb-note lb-err">{error}</p>;
  if (!check) return <p className="lb-mute lb-small">Checking the list...</p>;
  const partly = check.support_warnings ?? [];
  return (
    <div className="lb-checks">
      {check.valid ? (
        <p className="lb-note">
          Legal for Modern: {check.mainboard_size} main deck, {check.sideboard_size} sideboard.
        </p>
      ) : (
        <ul className="lb-note lb-err">
          {check.errors.map((e, i) => (
            <li key={i}>{problemText(e)}</li>
          ))}
        </ul>
      )}
      {check.warnings.length > 0 && (
        <ul className="lb-note lb-warn">
          {check.warnings.map((w, i) => (
            <li key={i}>{problemText(w)}</li>
          ))}
        </ul>
      )}
      {partly.length > 0 && (
        <details className="lb-note lb-warn" open={!fold}>
          <summary>May not be fully supported ({partly.length})</summary>
          <ul>
            {partly.map((w) => (
              <li key={w.card}>
                <span className="lb-tag">{w.status === "unaudited" ? "likely not working" : w.status}</span>{" "}
                <strong>{w.card}</strong>
                {w.clauses?.length ? `: ${w.clauses.map((c) => c.text).join("; ")}` : ""}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

export function Tag({ children }: { children: ReactNode }) {
  return <span className="lb-tag">{children}</span>;
}

/** A button that asks once more before it does what can not be taken back. */
export function Sure({ label, sure, onSure }: { label: string; sure: string; onSure: () => void }) {
  const [asked, setAsked] = useState(false);
  return (
    <button
      type="button"
      className={asked ? "lb-bad" : ""}
      onBlur={() => setAsked(false)}
      onClick={() => {
        if (asked) onSure();
        setAsked(!asked);
      }}
    >
      {asked ? sure : label}
    </button>
  );
}

/** A sheet over the page: the browser keeps the focus inside, gives it back on
 * close and closes it on Escape. */
export function Modal({ label, onClose, children }: { label: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      ref={ref}
      className="lb-veil"
      aria-label={label}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
    >
      {children}
    </dialog>
  );
}
