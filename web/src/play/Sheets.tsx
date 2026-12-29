// Small windows the player opens: pass until, more, and the keys.
import type { ReactNode } from "react";
import type { Controller } from "../game/controller";
import type { PassUntil } from "../game/rules";
import { HELP } from "./keys";

export type SheetName = "until" | "more" | "keys";

function Sheet({ title, close, children }: { title: string; close(): void; children: ReactNode }) {
  return (
    <>
      <div className="backdrop" onClick={close} />
      <div className="sheet" role="dialog" aria-label={title} data-testid="sheet">
        <h2>{title}</h2>
        {children}
        <button type="button" className="quiet" onClick={close}>
          Close
        </button>
      </div>
    </>
  );
}

const UNTIL: [PassUntil, string][] = [
  ["something", "Until something happens"],
  ["end_of_turn", "Until end of turn"],
  ["my_next_turn", "Until my next turn"],
  ["stack_empty", "Until the stack is empty"],
];

export function Sheets({ name, open, controller, menu, view }: { name: SheetName; open(name: SheetName | null): void; controller: Controller; menu: ReactNode; view(zone: "decklist" | "sideboard"): void }) {
  const close = () => open(null);
  const then = (run: () => unknown) => () => {
    close();
    run();
  };
  if (name === "until") {
    return (
      <Sheet title="Pass until" close={close}>
        {UNTIL.map(([until, label]) => (
          <button key={until} type="button" onClick={then(() => controller.passing.passUntil(until))}>
            {label}
          </button>
        ))}
      </Sheet>
    );
  }
  if (name === "keys") {
    return (
      <Sheet title="Keys" close={close}>
        <dl className="keys">
          {HELP.map(([key, what]) => (
            <div key={key}>
              <dt>{key}</dt>
              <dd>{what}</dd>
            </div>
          ))}
        </dl>
      </Sheet>
    );
  }
  const armed = controller.getState().concedeArmed;
  return (
    <Sheet title="More" close={close}>
      {menu}
      <button type="button" data-testid="more-decklist" onClick={then(() => view("decklist"))}>
        Our decklist
      </button>
      <button type="button" data-testid="more-sideboard" onClick={then(() => view("sideboard"))}>
        Our sideboard
      </button>
      <label>
        <input type="checkbox" checked={controller.passing.keepPriority()} onChange={(e) => controller.passing.setKeepPriority(e.target.checked)} />
        Keep priority: {controller.passing.keepPriority() ? "on" : "off"}
      </label>
      <button type="button" onClick={() => open("keys")}>
        Keys
      </button>
      <button type="button" data-testid="concede" onClick={() => controller.concede()}>
        {armed ? "Concede: confirm" : "Concede"}
      </button>
      <a href="/">Lobby</a>
    </Sheet>
  );
}
