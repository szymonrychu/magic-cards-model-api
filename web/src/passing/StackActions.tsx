/** What the stack offers for the server's passing. They fit the `rowActions`
 * and `footerActions` of the stack panel. */
import type { SlotProps } from "../play/slots";
import type { StackEntry } from "../api/types";
import { serverOf } from "./server";

export function StackRowActions({ controller, board, object }: SlotProps & { object: StackEntry }) {
  const passing = serverOf(controller.rules);
  if (!passing || !board.you) return null;
  const stopped = passing.view()?.one_time_stops.some((s) => s.object_id === object.id) ?? false;
  const yielded = passing.yielded(object);
  const asked = controller.question();
  const top = board.stack[board.stack.length - 1];
  // A yes-or-no question standing while the top object resolves.
  const entry =
    asked?.kind === "may" && asked.player === board.you && object.id === top?.id && asked.source
      ? { name: asked.source, text: ("text" in top ? top.text : null) ?? null, prompt: asked.prompt }
      : null;
  return (
    <div className="stack-actions">
      <button type="button" data-testid="stop-before" disabled={stopped} onClick={() => void passing.stopBefore(object.id!)}>
        {stopped ? "Stops before this" : "Stop before this"}
      </button>
      <button type="button" data-testid="always-yield" aria-pressed={yielded} onClick={() => void passing.toggleYield(object)}>
        {yielded ? "Yielding: stop it" : "Always yield to this"}
      </button>
      {entry && (
        <>
          <button type="button" data-testid="always-yes" onClick={() => void passing.autoAnswer(entry, true)}>
            Always yes
          </button>
          <button type="button" data-testid="always-no" onClick={() => void passing.autoAnswer(entry, false)}>
            Always no
          </button>
        </>
      )}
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
