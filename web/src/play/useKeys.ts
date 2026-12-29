// The keyboard of the game page.
import { useEffect, useRef } from "react";
import type { Controller } from "../game/controller";
import { command, isTextField, type KeyCommand } from "./keys";

export interface Held {
  w: boolean;
  keep: boolean;
}

interface Options {
  held: Held;
  /** Q and E show something while they are down. */
  peek(what: "zoom" | "faceDown", on: boolean): void;
  escape(): void;
  help(): void;
  /** A viewer, a menu or a sheet is open: no key acts on what lies under it. */
  covered(): boolean;
}

const MAC = /Mac|iPhone|iPad/.test(globalThis.navigator?.platform ?? "");

export function useKeys(controller: Controller, options: Options) {
  const live = useRef(options);
  useEffect(() => {
    live.current = options;
  });
  useEffect(() => {
    // the keyboard moved the focus, as opposed to a pointer
    let tabbed = false;
    const run: Record<KeyCommand, () => unknown> = {
      main: () => controller.pressMain(),
      passSomething: () => controller.passing.passUntil("something"),
      yes: () => controller.answer(true),
      no: () => controller.answer(false),
      cancelAll: () => controller.passing.cancelAll(),
      yieldTurn: () => controller.passing.passUntil("end_of_turn"),
      stackTriggers: () => controller.passing.stackTriggers(),
      skipStops: () => controller.passing.skipStops(),
      undo: () => controller.undo(),
      escape: () => live.current.escape(),
      help: () => live.current.help(),
    };
    const hold = (event: KeyboardEvent, on: boolean) => {
      const { held, peek } = live.current;
      held.keep = event.shiftKey || (!MAC && event.ctrlKey);
      const key = event.key.toLowerCase();
      if (key === "w") held.w = on && !event.ctrlKey && !event.metaKey;
      if (key === "q") peek("zoom", on);
      if (key === "e") peek("faceDown", on);
    };
    const down = (event: KeyboardEvent) => {
      if (event.key === "Tab") tabbed = true;
      const typing = isTextField(event.target);
      if (!typing) hold(event, true);
      const onButton = tabbed && !!(event.target as HTMLElement).closest?.("button, a, input, label");
      const asked = command(event, { typing, onButton });
      if (!asked) return;
      const busy = controller.getState().busy > 0 && ["main", "yes", "no", "passSomething", "yieldTurn"].includes(asked);
      if (asked !== "escape" && asked !== "help" && live.current.covered()) return;
      if (busy) return event.preventDefault();
      // or the focused button would be pressed as well
      event.preventDefault();
      void run[asked]();
    };
    const up = (event: KeyboardEvent) => {
      hold(event, false);
      if (event.code === "Space" && !tabbed && !isTextField(event.target)) event.preventDefault();
    };
    const pointed = (event: PointerEvent) => {
      tabbed = false;
      live.current.held.keep = event.shiftKey || (!MAC && event.ctrlKey);
    };
    const away = () => {
      live.current.held.w = live.current.held.keep = false;
      live.current.peek("zoom", false);
      live.current.peek("faceDown", false);
    };
    addEventListener("keydown", down);
    addEventListener("keyup", up);
    addEventListener("pointerdown", pointed, true);
    addEventListener("blur", away);
    return () => {
      removeEventListener("keydown", down);
      removeEventListener("keyup", up);
      removeEventListener("pointerdown", pointed, true);
      removeEventListener("blur", away);
    };
  }, [controller]);
}
