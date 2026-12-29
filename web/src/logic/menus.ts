import * as raw from "../../../ui/menus.js";
import type { ActionRow, Card, PlayPermission } from "../api/types";
import type { Ability } from "./mana";

export type MenuItem = { key: string; label: string; sublabel?: string; disabled?: boolean; match?: unknown };
export type HandPlan = {
  kind: "land" | "cast" | "menu";
  isLand?: boolean;
  specials?: string[];
  cycling?: unknown[];
  landFace?: string | null;
  spellFaces?: unknown[];
};
export type PermanentMenuPlan = {
  kind: "activate" | "menu";
  abilityIndex?: number;
  abilities?: Ability[];
  vehicle?: boolean;
  station?: boolean;
  equipment?: boolean;
  room?: boolean;
  doors?: string[];
  levelUp?: boolean;
  reconfigure?: boolean;
  attach?: boolean;
  unattach?: boolean;
};

export const menus = raw as unknown as {
  handMenuItems(plan: HandPlan, card: Card, actingFor: string | null): MenuItem[];
  permissionMenuItems(permission: PlayPermission): MenuItem[];
  abilityMenuItems(plan: PermanentMenuPlan, card: Card): MenuItem[];
  listsEveryAlternative(card: Card): boolean;
  equipTargetMenuItems(lines: string[]): MenuItem[];
  reconfigureTargetMenuItems(lines: string[]): MenuItem[];
  manaAbilityMenuItems(abilities: Ability[]): MenuItem[];
  manaMenuItems(colors: string[]): MenuItem[];
  defenderMenuItems(defenders: Array<{ id: string; label: string }>): MenuItem[];
  enrichItems(items: MenuItem[], rows: ActionRow[]): MenuItem[];
};
