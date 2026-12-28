// The touch screen layout (phones and tablets) is for every device whose main
// pointer is a finger. The `ui/touch/*.css` links in `index.html` carry the
// same query.

export const COARSE = "(pointer: coarse)";

/** True when the pointer is coarse; false under Node. Asked anew each time. */
export function touchUi(win = globalThis.window) {
  return Boolean(win?.matchMedia?.(COARSE).matches);
}
