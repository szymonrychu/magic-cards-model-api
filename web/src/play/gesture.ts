/** What a finger or a mouse button on a card turns into. Pure: the page feeds
 * it the pointer and the hold timer. */
export const HOLD_MS = 350;
export const SLOP = 10;
/** How far up a card is pushed to be played. */
export const PUSH = 40;

export interface Press {
  x: number;
  y: number;
  /** A hand card can be dragged or pushed up. */
  draggable: boolean;
  dragging: boolean;
  /** Moved too far to be a tap or a long press. */
  moved: boolean;
  /** The long press has shown the card. */
  held: boolean;
}

export const press = (x: number, y: number, draggable: boolean): Press => ({
  x,
  y,
  draggable,
  dragging: false,
  moved: false,
  held: false,
});

export function move(state: Press, x: number, y: number): Press {
  if (state.held || state.moved || Math.hypot(x - state.x, y - state.y) <= SLOP) return state;
  return { ...state, moved: true, dragging: state.draggable };
}

/** The hold timer: a card held still is shown. */
export function hold(state: Press): Press {
  return state.moved ? state : { ...state, held: true };
}

/** "tap" leaves the click to do its work; "none" swallows it. */
export function release(state: Press, y: number): "tap" | "play" | "none" {
  if (state.held) return "none";
  if (!state.moved) return "tap";
  return state.dragging && state.y - y >= PUSH ? "play" : "none";
}

/** The first tap of a finger only raises a hand card: a land drop can not be
 * undone. The second plays it, or opens its menu. */
export function handTap(pointer: string | null, raised: string | null, id: string): "raise" | "play" {
  return pointer === "touch" || pointer === "pen" ? (raised === id ? "play" : "raise") : "play";
}
