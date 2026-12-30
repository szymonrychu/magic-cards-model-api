/** Grouping and filtering for the card viewer and picker. No page access. */
import { accessibleName } from "../cards/describe";
import type { CardView } from "../cards/types";

export interface Item {
  id: string;
  name: string;
  /** Absent for something that is not a card, such as an ability. */
  card?: CardView;
  text?: string;
  count?: number;
  note?: string;
  /** Whose card it is, where the list may hold both players'. */
  mine?: boolean;
}

export interface Group {
  key: string;
  items: Item[];
  count: number;
}

export const TYPES = ["Creature", "Instant", "Sorcery", "Artifact", "Enchantment", "Planeswalker", "Battle", "Land"];

/** CR 406.4's piles in a player's words. "linked" (CR 607) is bookkeeping. */
export function pileName(marker: string | undefined): string | undefined {
  if (!marker || marker === "linked") return undefined;
  return marker === "adventured" ? "On an adventure" : marker.charAt(0).toUpperCase() + marker.slice(1);
}

/** Cards that look and belong alike in one group. Face-down cards never group. */
export function group(items: Item[]): Group[] {
  const groups = new Map<string, Group>();
  for (const item of items) {
    const hidden = item.card && !item.card.face_up;
    const card = item.card;
    const key = hidden || !card ? item.id : [accessibleName(card), card.type_line, card.owner, card.controller, item.mine, item.note].join("|");
    const found = groups.get(key) ?? { key, items: [], count: 0 };
    found.items.push(item);
    found.count += item.count ?? 1;
    groups.set(key, found);
  }
  return [...groups.values()];
}

export function matches(item: Item, name: string, type: string): boolean {
  if (type && !(item.card?.type_line ?? "").includes(type)) return false;
  return item.name.toLowerCase().includes(name.trim().toLowerCase());
}

export const typesOf = (items: Item[]) => TYPES.filter((type) => items.some((i) => matches(i, "", type)));

/** The mainboard of a decklist text, the way the server reads it (decks.py). */
export function mainboard(text: string): Array<{ count: number; name: string }> {
  const out = new Map<string, number>();
  let side = false;
  let seen = false;
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (!line) side ||= seen;
    if (!line || line.startsWith("#") || line.startsWith("//")) continue;
    seen = true;
    const header = /^(deck|sideboard):?$/i.exec(line);
    if (header) {
      side = header[1].toLowerCase() === "sideboard";
      continue;
    }
    if (side || /^sb:/i.test(line)) continue;
    const entry = /^(\d+)x?\s+(.+)$/i.exec(line);
    if (!entry) continue;
    const name = entry[2].replace(/\s*\[[^\]]+\](\s+\S+)?\s*$/, "");
    out.set(name, (out.get(name) ?? 0) + Number(entry[1]));
  }
  return [...out].map(([name, count]) => ({ name, count }));
}

/** A card of the library is found under its front face's name. */
export const front = (name: string) => name.split("/")[0].trim().toLowerCase();
