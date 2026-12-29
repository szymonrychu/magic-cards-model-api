import * as raw from "../../../ui/mana.js";
import type { Board, Card } from "../api/types";

export type Ability = NonNullable<Card["abilities"]>[number];

export const mana = raw as unknown as {
  untappedSources(board: Board, player?: string): string[];
  manaAbilities(card: Card): Ability[];
  colorChoices(card: Card, abilityIndex: number): string[];
};
