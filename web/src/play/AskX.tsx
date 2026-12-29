// The number a special action needs before it can be sent (suspend X).
import { useState } from "react";
import type { Controller } from "../game/controller";
import type { State } from "../game/store";

export function AskX({ controller, ask }: { controller: Controller; ask: NonNullable<State["ask"]> }) {
  const [x, setX] = useState(ask.minimum);
  return (
    <>
      <p>
        X for {ask.name} <input type="number" min={ask.minimum} value={x} onChange={(e) => setX(Number(e.target.value))} />
      </p>
      <footer className="strip-foot">
        <button type="button" onClick={controller.cancel}>
          Cancel
        </button>
        <button type="button" className="primary" onClick={() => controller.special(ask.cardId, ask.keyword, x)}>
          Set X
        </button>
      </footer>
    </>
  );
}
