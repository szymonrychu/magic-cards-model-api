import * as raw from "./js/actions.js";
import type { Affordance, Card } from "../api/types";

export type Slot = {
  index: number;
  requirementIndex: number;
  label: string;
  count: number | null;
  minimum: number;
  mode: number | null;
  targets: string[];
};
export type Pin = { card_id: string; color: string | null; ability_index: number | null };
export type ActionKind = "cast" | "activate" | "crew" | "station" | "special" | "cycle";
export type Action = {
  kind: ActionKind;
  cardId: string;
  card: Card;
  abilityIndex: number | null;
  keyword: string | null;
  fromZone: string | null;
  spellFace: string | null;
  modes: number[];
  optionalCosts: Record<string, number>;
  xValue: number | null;
  color: string | null;
  altCost: number | null;
  choosing: string[];
  convoke: string[];
  delve: string[];
  improvise: string[];
  crewing: string[];
  tapping: string | null;
  slots: Slot[];
  shares: Record<string, number>;
  pinned: Pin[];
  freeTargets: string[];
  focusSlot: number | null;
  affordance: Affordance | null;
  error: string | null;
  holdPriority: boolean | null;
  done: boolean;
  picking: boolean | null;
  /** Ids chosen for each mandatory cost, in the affordance's order. */
  costs?: string[][];
  /** Cost groups paid with their "or pay" instead. */
  orPay?: number[];
  costFocus?: number | null;
};
export type BeginExtra = Partial<Pick<Action, "abilityIndex" | "keyword" | "fromZone" | "spellFace">> & {
  altName?: string;
  plain?: boolean;
};
type Toggle = (action: Action, id: string) => Action;

export const actions = raw as unknown as {
  begin(kind: ActionKind, card: Card, extra?: BeginExtra): Action;
  needsChoices(card: Card, abilityIndex: number | null, spellFace?: string | null): boolean;
  needsExplicitFire(action: Action, finger?: boolean): boolean;
  readyToFire(action: Action): boolean;
  needsX(action: Action): boolean;
  modesReady(action: Action): boolean;
  affordanceQuery(action: Action): {
    ability_index?: number;
    modes?: number[];
    x_value?: number;
    spell_face?: string;
  };
  withAffordance(action: Action, affordance: Affordance): Action;
  endpointFor(action: Action): string;
  isManaAbility(action: Action): boolean;
  bodyFor(action: Action, player: string, untapped: string[]): Record<string, unknown>;
  targetSlotIndex(action: Action): number;
  toggleMode(action: Action, n: number): Action;
  setX(action: Action, n: number | null): Action;
  setOptionalCost(action: Action, keyword: string, times: number): Action;
  chooseColor(action: Action, color: string): Action;
  chooseAltCost(action: Action, index: number): Action;
  chooseTarget: Toggle;
  addFreeTarget: Toggle;
  togglePitch: Toggle;
  toggleConvoke: Toggle;
  toggleDelve: Toggle;
  toggleImprovise: Toggle;
  toggleCrewing: Toggle;
  selectTapping: Toggle;
  setShare(action: Action, id: string, n: number): Action;
  pinSource(action: Pick<Action, "pinned">, id: string, color: string | null, abilityIndex: number | null): Action;
  unpinSource(action: Action, id: string): Action;
  markDone(action: Action): Action;
  xRange(action: Action, rows: unknown[]): [number, number | null] | null;
  clampX(n: number, range: [number, number | null] | null): number;
  faceBeingCast(action: Action): { name: string; mana_cost?: string | null } | null;
  additionalCosts(card: Card): AdditionalCost[];
  optionalCostTimes(action: Action, keyword: string): number;
  optionalCostOffer(
    action: Action,
    rows: unknown[],
    keyword: string | null | undefined,
  ): { affordable?: string; unaffordable_reason?: string | null } | null;
};
export type AdditionalCost = {
  keyword?: string | null;
  cost: string;
  rule: string;
  understood?: boolean;
  repeatable?: boolean;
};
