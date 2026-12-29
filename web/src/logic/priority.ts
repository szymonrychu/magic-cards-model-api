import * as raw from "../../../ui/priority.js";
import type { Board, StackEntry } from "../api/types";

export type Side = "mine" | "theirs";
export type Stops = {
  mine: string[];
  theirs: string[];
  onStack: boolean;
  keepPriorityByDefault: boolean;
  oneClick: boolean;
  askAttackers: boolean;
  askBlockers: boolean;
  autoForced: boolean;
  autoPassNothing: boolean;
  tappedToast: boolean;
  yieldTo: unknown[];
};
/** The switches of the approved settings list; the rest of `Stops` is fixed. */
export type StopFlag = "onStack" | "keepPriorityByDefault" | "askAttackers" | "autoPassNothing";

export const priority = raw as unknown as {
  STEPS: string[];
  stepPosition(board: Board): string;
  loadStops(storage: Storage | null): Stops;
  saveStops(storage: Storage | null, stops: Stops): void;
  toggleYield(stops: Stops, object: StackEntry): Stops;
  isYielded(object: StackEntry, stops: Stops): boolean;
  stopSide(stops: Stops, step: string): "off" | "mine" | "theirs" | "both";
  nextStopSide(stops: Stops, step: string): "off" | "mine" | "theirs" | "both";
  passButtonsFor(board: Board): Array<"pass" | "pass_until">;
  advanceOffered(board: Board): boolean;
  concedeIntent(armed: boolean): "arm" | "concede";
};
