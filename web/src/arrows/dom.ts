/** The elements arrows start and end on, and the part of them that is in sight. */
import { settledRect } from "../motion/rect";
import { box, type Box } from "./geometry";
import type { End } from "./specs";

const quote = (value: string) => CSS.escape(value);

export function endElement(root: HTMLElement, end: End, you: string, source: boolean): HTMLElement | null {
  const find = (selector: string) => root.querySelector<HTMLElement>(selector);
  if ("card" in end) return find(`.zone [data-card-id="${quote(end.card)}"]`);
  if ("stack" in end) {
    // the large view of the opponent's spell, its row, or the panel's head when the rows are put away
    const row = find(`[data-stack-row="${quote(end.stack)}"]`);
    return (
      (source ? find(`[data-big-spell="${quote(end.stack)}"]`) : null) ??
      (row?.offsetWidth ? row : null) ??
      find("[data-stack-folded], [data-stack-head]")
    );
  }
  const side = end.player === you ? "my" : "opp";
  // an arrow at a player lands on the border of their panel
  return find("pile" in end ? `[data-testid="${side}-${end.pile}"]` : `.panel-${side}`);
}

/** What a scrolled or half shown row leaves in sight, or a sliver at its edge. */
export function visibleBox(element: Element, root: Element): Box {
  const r = settledRect(element);
  let l = r.left, t = r.top, right = r.right, b = r.bottom;
  for (let node = element.parentElement, child: Element = element; node && node !== root; child = node, node = node.parentElement) {
    // a fixed box, like the moved stack panel, is clipped by nothing above it
    if (getComputedStyle(child).position === "fixed") break;
    const { overflowX, overflowY } = getComputedStyle(node);
    if (overflowX === "visible" && overflowY === "visible") continue;
    const q = node.getBoundingClientRect();
    l = Math.min(Math.max(l, q.left), q.right - 2);
    t = Math.min(Math.max(t, q.top), q.bottom - 2);
    right = Math.max(Math.min(right, q.right), l + 2);
    b = Math.max(Math.min(b, q.bottom), t + 2);
  }
  return box(l, t, right - l, b - t);
}
