import * as raw from "../../../ui/targeting.js";
import type { Affordance } from "../api/types";
import type { Slot } from "./actions";

export const targeting = raw as unknown as {
  canFill(affordance: Affordance | null, slot: Slot, id: string): boolean;
  fill(slots: Slot[], slotIndex: number, id: string): Slot[];
  activeSlotIndex(slots: Slot[]): number;
  candidateIds(affordance: Affordance | null, slot: Slot): string[];
  divisionTotal(division: NonNullable<Affordance["division"]>, xValue: number | null): number | null;
};
