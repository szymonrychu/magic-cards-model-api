/** What a card says about itself: its chips, its picture and its spoken name. */
import type { CardView } from "./types";

/** Why a card or a player is lit while something is being chosen. */
export type Mark = "candidate" | "chosen" | "paying";

const MARKS: Record<Mark, string> = { candidate: "can be chosen", chosen: "chosen", paying: "will pay" };

export interface CardFlags {
  mark?: Mark;
  attacking?: boolean;
  blocking?: boolean;
  phased?: boolean;
  playable?: boolean;
  ringBearer?: boolean;
  /** How many cards a pile stands for. */
  count?: number;
  /** Cards exiled with this permanent. */
  linked?: number;
}

export interface Chip {
  tone: "plain" | "warn" | "counter" | "info";
  text: string;
  /** For a tile too small for the words. */
  short: string;
}

export type PictureSize = "art_crop" | "normal" | "large";

const has = (card: CardView, type: string) => new RegExp(`\\b${type}\\b`, "i").test(card.type_line ?? "");

export const isCreature = (card: CardView) => has(card, "creature");

/** The counter shown where the card prints it, not as a chip. */
export function cornerCounter(card: CardView): { kind: "loyalty" | "defense"; value: number } | null {
  const counters = card.counters ?? {};
  // the face it shows now: the back of a card that was not turned over says nothing
  const shown = { ...card, type_line: card.type_line?.split("//")[0] };
  if (has(shown, "planeswalker")) return { kind: "loyalty", value: counters.loyalty ?? 0 };
  if (has(shown, "battle")) return { kind: "defense", value: counters.defense ?? 0 };
  return null;
}

export function powerChange(card: CardView): { power: "up" | "down" | ""; toughness: "up" | "down" | "" } {
  const way = (now?: number | null, printed?: number | null) =>
    now == null || printed == null || now === printed ? "" : now > printed ? "up" : "down";
  return {
    power: way(card.power, card.printed_power),
    toughness: way(card.toughness, card.printed_toughness),
  };
}

/** As many chips as there is room for, in the words given room; the last says
 * how many are left out. */
export function fitting(all: Chip[], room: number, label: (chip: Chip) => string | null = (c) => c.text): Chip[] {
  const able = all.flatMap((chip) => {
    const text = label(chip);
    return text === null ? [] : [{ ...chip, text }];
  });
  if (able.length === all.length && able.length <= room) return able;
  const shown = able.slice(0, Math.max(0, room - 1));
  const rest = all.length - shown.length;
  return [...shown, { tone: "plain", text: `+${rest}`, short: `+${rest}` }];
}

export function chips(card: CardView, flags: CardFlags = {}): Chip[] {
  const out: Chip[] = [];
  const add = (tone: Chip["tone"], text: string, short = text) => out.push({ tone, text, short });
  const onBoard = card.zone === "battlefield";
  const status = card.status ?? {};
  if (flags.phased) add("info", "Phased out", "Ph");
  if (onBoard && card.summoning_sick && isCreature(card)) add("plain", "Sick", "zz");
  const corner = cornerCounter(card);
  for (const [kind, amount] of Object.entries(card.counters ?? {})) {
    if (!amount || kind === corner?.kind) continue;
    if (kind === "+1/+1") add("counter", `+1/+1 x${amount}`, `+${amount}`);
    else if (kind === "-1/-1") add("warn", `-1/-1 x${amount}`, `-${amount}`);
    else add("counter", `${kind} ${amount}`, `${kind.slice(0, 2)}${amount}`);
  }
  if (status.goaded_by?.length) add("warn", "Goaded", "Goad");
  if (status.suspected) add("warn", "Suspected", "Susp");
  if (status.exerted) add("warn", "Exerted", "Exe");
  if (status.monstrous) add("info", "Monstrous", "Mon");
  if (status.saddled) add("info", "Saddled", "Sad");
  if (status.class_level) add("info", `Level ${status.class_level}`, `L${status.class_level}`);
  if (status.unlocked_doors?.length) add("info", status.unlocked_doors.join(", "), "Door");
  if (card.prepared) add("info", "Prepared", "Prep");
  if (status.loyalty_used) add("plain", "Used", "Used");
  if (flags.ringBearer) add("info", "Ring-bearer", "Ring");
  if (card.choice) add("info", card.choice.value);
  if (status.token) add("plain", "Token", "T");
  if (status.is_copy) add("plain", "Copy", "C");
  if (flags.linked) add("info", `${flags.linked} exiled`, `x${flags.linked}`);
  return out;
}

/** The full accessible name: what a player could read off the card and its place. */
export function accessibleName(card: CardView, flags: CardFlags = {}): string {
  const corner = cornerCounter(card);
  const parts = [
    card.face_up ? card.name : (card.card_name ?? "Face-down card"),
    !card.face_up && card.card_name && "face down",
    card.zone,
    card.power != null && `${card.power}/${card.toughness}`,
    corner && `${corner.kind} ${corner.value}`,
    card.damage ? `${card.damage} damage` : "",
    card.tapped && "tapped",
    flags.attacking && "attacking",
    flags.blocking && "blocking",
    card.attached_to && `attached to ${card.attached_to.name}`,
    ...chips(card, flags).map((chip) => chip.text),
    flags.count && flags.count > 1 ? `${flags.count} of them` : "",
    flags.playable && "can be played now",
    flags.mark && MARKS[flags.mark],
  ];
  return parts.filter(Boolean).join(", ");
}

/** The card view's picture in another size; views link only the board's sizes. */
export function pictureUrl(card: CardView, size: PictureSize): string | null {
  const url = size === "art_crop" ? (card.art_crop ?? card.image) : card.image;
  return url ? url.replace(/size=[a-z_]+/, `size=${size}`) : null;
}

/** A name for a tile: the whole of it, or its telling word when it cannot fit. */
export function tileName(name: string, width: number): { text: string; size: number } {
  let text = name;
  const fits = (value: string, size: number) => value.length * size * 0.56 <= width - 6;
  const min = 8;
  const max = Math.max(min, Math.round(width * 0.14));
  if (!fits(text, min)) {
    const words = name.split(/[\s,]+/).filter((word) => word.length > 2);
    text = / (of|the) /.test(name) ? words[0] : (words[words.length - 1] ?? name);
  }
  let size = max;
  while (size > min && !fits(text, size)) size--;
  return { text, size };
}
