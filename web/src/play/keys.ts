/** Magic Online's keys. Pure: what one key press asks for. */
export type KeyCommand =
  | "main"
  | "passSomething"
  | "yes"
  | "no"
  | "cancelAll"
  | "yieldTurn"
  | "stackTriggers"
  | "skipStops"
  | "undo"
  | "escape"
  | "help";

export interface KeyPress {
  key: string;
  code: string;
  ctrlKey?: boolean;
  metaKey?: boolean;
  repeat?: boolean;
}

export interface Where {
  /** A text field has the focus. */
  typing: boolean;
  /** A button the keyboard moved to has the focus. */
  onButton: boolean;
}

const KEYS: Record<string, KeyCommand> = {
  "1": "main",
  Space: "main",
  Enter: "main",
  F2: "main",
  "2": "passSomething",
  F4: "passSomething",
  "3": "yes",
  "4": "no",
  "5": "cancelAll",
  F3: "cancelAll",
  "6": "yieldTurn",
  F6: "yieldTurn",
  "7": "stackTriggers",
  "8": "skipStops",
  F8: "skipStops",
  Escape: "escape",
  "?": "help",
};

export function command(press: KeyPress, where: Where): KeyCommand | null {
  if (where.typing) return null;
  if (press.ctrlKey || press.metaKey) {
    // the rest of the keys held with Ctrl belong to the browser
    return press.key.toLowerCase() === "z" && !press.repeat ? "undo" : null;
  }
  if (press.repeat) return null;
  // Shift keeps priority, so a digit is read by its key and not by its sign
  const digit = /^Digit([1-8])$/.exec(press.code)?.[1];
  const name = press.code === "Space" ? "Space" : (digit ?? press.key);
  // Space or Enter on a button presses that button, once
  if ((name === "Space" || name === "Enter") && where.onButton) return null;
  return KEYS[name] ?? null;
}

export function isTextField(target: EventTarget | null): boolean {
  const element = target as (HTMLElement & { type?: string }) | null;
  if (!element?.tagName) return false;
  if (element.isContentEditable || element.tagName === "TEXTAREA" || element.tagName === "SELECT") return true;
  return element.tagName === "INPUT" && !["checkbox", "radio", "button", "submit", "range"].includes(element.type ?? "");
}

export const HELP: [string, string][] = [
  ["1, Space, Enter, F2", "the main button: on to the next stop"],
  ["2, F4", "pass this turn until something happens"],
  ["3 / 4", "yes / no"],
  ["5, F3", "cancel all yields and runs"],
  ["6, F6", "yield through this turn, whatever is cast"],
  ["7", "stack identical triggers automatically"],
  ["8, F8", "skip stops for the rest of the game while there is nothing to do"],
  ["Shift, held (Ctrl too, not on a Mac)", "keep priority for this cast"],
  ["Ctrl+Z, Cmd+Z", "take back the last mana ability"],
  ["W, held", "tap a land for its first mana"],
  ["Q, held", "zoom the card under the pointer"],
  ["E, held", "look at your own face-down cards"],
  ["Esc", "cancel"],
  ["?", "this list"],
];
