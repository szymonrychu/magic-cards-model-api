import type { Board } from "../api/types";
import { control } from "../logic/control";
import type { State } from "./store";

export type Waiting = "me" | "decision" | "opponent" | "over";

/** Whether this seat is asked something that is not plain priority. */
function asked(board: Board, state: State): boolean {
  const you = board.you;
  if (!you) return false;
  const pregame = board.pregame;
  if (pregame) {
    return pregame.step === "mulligan"
      ? pregame.awaiting_mulligan.includes(you)
      : pregame.opening_hand_actor === you;
  }
  const pending = board.pending_decision;
  if (pending) return control.decisionIsMine(board, pending);
  return state.action !== null;
}

/** The value of `body[data-waiting-for]`, what scripts and agents wait on. */
export function waitingFor(board: Board, state: State): Waiting {
  if (board.winner || board.drawn) return "over";
  if (asked(board, state)) return "decision";
  return !board.pregame && control.holdsPriority(board) ? "me" : "opponent";
}

type Watched = { board(): Board | null; getState(): State; subscribe(listener: () => void): () => void };

/** Keeps `data-waiting-for`, `.busy` and `aria-busy` of `element` (the page's
 * body) current. Returns the unsubscribe. */
export function mirrorWaiting(controller: Watched, element: HTMLElement): () => void {
  const write = () => {
    const board = controller.board();
    const state = controller.getState();
    element.dataset.waitingFor = board ? waitingFor(board, state) : "";
    element.classList.toggle("busy", state.busy > 0);
    if (state.busy > 0) element.setAttribute("aria-busy", "true");
    else element.removeAttribute("aria-busy");
  };
  write();
  return controller.subscribe(write);
}
