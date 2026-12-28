// The switch for the touch screen layout (phones and tablets): every device
// whose main pointer is a finger. While `READY` is false, only a browser that
// opened the page with `?touch-ui=1` gets it, so unfinished parts can be
// released without anyone seeing them.

export const PREVIEW_KEY = "mcm.touchPreview";
export const COARSE = "(pointer: coarse)";

const READY = false;
let on = false;

/** Whether `?touch-ui=` or the stored copy of it asks for the preview. Stored,
 * so it survives the step from the lobby to `/<game id>/`; `0` clears it. */
function previewAsked(win) {
  const asked = new URLSearchParams(win?.location?.search || "").get("touch-ui");
  try {
    if (asked === "1") win.localStorage.setItem(PREVIEW_KEY, "1");
    if (asked === "0") win.localStorage.removeItem(PREVIEW_KEY);
    return win.localStorage.getItem(PREVIEW_KEY) === "1";
  } catch {
    // no usable storage: the address alone counts, for this page load
    return asked === "1";
  }
}

/** Called first by `main()`: sets the switch and, when it is on, loads the
 * `ui/touch/*.css` links, which apply on a coarse pointer. */
export function applyTouchUi(win = globalThis.window, doc = globalThis.document) {
  on = previewAsked(win) || READY;
  if (!on) return;
  for (const link of doc.querySelectorAll("link[data-touch]")) {
    link.media = COARSE;
    link.href = link.dataset.href;
  }
}

/** True when the switch is on and the pointer is coarse; false under Node. */
export function touchUi(win = globalThis.window) {
  return on && Boolean(win?.matchMedia?.(COARSE).matches);
}
