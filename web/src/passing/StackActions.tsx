/** What the stack and a yes-or-no question offer for the server's passing: `rowActions` and
 * `footerActions` of the stack panel, `AlwaysAnswer` in the question's window. */
import { useRef, useState } from "react";
import { DOUBLE_CLICK_MS } from "../game/controller";
import { pressGuard } from "../game/press";
import type { SlotProps } from "../play/slots";
import type { StackEntry } from "../api/types";
import { control } from "../logic/control";
import { serverOf } from "./server";

/** Always yes and always no, for a yes-or-no question standing while the top of
 * the stack resolves. */
export function AlwaysAnswer({ controller, board }: Pick<SlotProps, "controller" | "board">) {
  const passing = serverOf(controller.rules);
  const asked = controller.question();
  const top = board.stack[0];
  if (!passing || !top || asked?.kind !== "may" || asked.player !== board.you || !asked.source) return null;
  const entry = { name: asked.source, text: ("text" in top ? top.text : null) ?? null, prompt: asked.prompt };
  return (
    <div className="stack-actions">
      <button type="button" data-testid="always-yes" onClick={() => !controller.unseen() && void passing.autoAnswer(entry, true)}>
        Always yes
      </button>
      <button type="button" data-testid="always-no" onClick={() => !controller.unseen() && void passing.autoAnswer(entry, false)}>
        Always no
      </button>
    </div>
  );
}

export function StackRowActions({ controller, board, object }: SlotProps & { object: StackEntry }) {
  const passing = serverOf(controller.rules);
  const [press] = useState(pressGuard);
  const pressed = useRef(0);
  if (!passing || !board.you) return null;
  const stopped = passing.view()?.one_time_stops.some((s) => s.object_id === object.id) ?? false;
  const yielded = passing.yielded(object);
  // the stack is sent top first
  const top = board.stack[0];
  // While we hold priority the top object resolves only on our own press.
  const pointless = object.id === top?.id && control.holdsPriority(board) && !passing.view()?.run;
  return (
    <div className="stack-actions">
      {!pointless && (
        <button
          type="button"
          data-testid="stop-before"
          aria-pressed={stopped}
          onPointerDown={() => press.press(String(stopped))}
          onPointerCancel={() => press.drop()}
          onClick={() => {
            // the second tap of a double tap takes nothing back
            if (!press.accept(String(stopped)) || Date.now() - pressed.current < DOUBLE_CLICK_MS) return;
            pressed.current = Date.now();
            void passing.stopBefore(object.id!, !stopped);
          }}
        >
          {stopped ? "Stops before this: take off" : "Stop before this"}
        </button>
      )}
      <button type="button" data-testid="always-yield" aria-pressed={yielded} onClick={() => void passing.toggleYield(object)}>
        {yielded ? "Yielding: stop it" : "Always yield to this"}
      </button>
    </div>
  );
}

export function StackFooterActions({ controller, board }: SlotProps) {
  const passing = serverOf(controller.rules);
  if (!passing || !board.you) return null;
  const on = passing.settings().on_stack;
  return (
    <div className="stack-actions">
      <button type="button" data-testid="pass-stack" onClick={() => void controller.passing.passUntil("stack_empty")}>
        Pass until the stack is empty
      </button>
      <button type="button" data-testid="stop-on-stack" aria-pressed={on} onClick={() => controller.rules.setFlag("onStack", !on)}>
        Stop on anything on the stack: {on ? "on" : "off"}
      </button>
    </div>
  );
}
