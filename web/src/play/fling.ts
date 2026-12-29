/** Further than this a finger drags: Android reports its moves from here on, and
 * Chromium asks only the first one. */
const TAKEN_FROM = 8;

/** Whether a finger put down on `target` may scroll nothing. */
function still(target: Element | null): boolean {
  for (let e = target; e; e = e.parentElement) {
    const { touchAction, overflowX, overflowY } = getComputedStyle(e);
    if (touchAction === "none") return true;
    if (/auto|scroll/.test(overflowX + overflowY)) return false;
  }
  return false;
}

/** Chromium starts a fling when a moving finger is lifted, also where
 * touch-action lets nothing scroll, and the next tap then only stops that fling:
 * no click for up to a second. A drag whose moves the page takes starts none. An
 * iPhone has no such fling, and there a taken move costs a tap its click. */
export function takeDrags(): (() => void) | undefined {
  // only iPhone and iPad know this property
  if (CSS.supports("-webkit-touch-callout", "none")) return;
  let from: Touch | null = null;
  const start = (e: TouchEvent) => (from = e.touches[0]);
  const move = (e: TouchEvent) => {
    const at = e.touches[0];
    if (!from || !e.cancelable || Math.hypot(at.clientX - from.clientX, at.clientY - from.clientY) <= TAKEN_FROM) return;
    if (still(e.target as Element)) e.preventDefault();
  };
  document.addEventListener("touchstart", start, { passive: true });
  document.addEventListener("touchmove", move, { passive: false });
  return () => {
    document.removeEventListener("touchstart", start);
    document.removeEventListener("touchmove", move);
  };
}
