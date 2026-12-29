/** The main button's answer, inside the window that asks: same words, same
 * reasons to be off, same guards. */
import { useState } from "react";
import type { Controller } from "../game/controller";
import { pressGuard } from "../game/press";

export function Decide({ controller, testid }: { controller: Controller; testid: string }) {
  const [guard] = useState(pressGuard);
  const main = controller.main();
  // while it runs, Stop is the main button's alone
  if (!main || main.run === "stop") return null;
  return (
    <button
      type="button"
      className="primary"
      data-testid={testid}
      disabled={main.disabled || controller.getState().busy > 0}
      onPointerDown={() => guard.press(main.meaning)}
      onPointerCancel={guard.drop}
      onKeyDown={guard.drop}
      // the second tap of a double tap is not an answer to what came next
      onClick={(e) => e.detail < 2 && guard.accept(main.meaning) && void controller.pressMain()}
    >
      {main.label}
    </button>
  );
}
