/** A page that could not be opened: plain words and the ways out. */
import type { ReactNode } from "react";
import "./deadend.css";

export function DeadEnd({ text, retry, children }: { text: string; retry?: boolean; children?: ReactNode }) {
  return (
    <div className="dead-end">
      <p data-testid="dead-end">{text}</p>
      {children}
      {retry && (
        <button type="button" onClick={() => location.reload()}>
          Try again
        </button>
      )}
      <a href="/">Lobby</a>
    </div>
  );
}
