/** What a card says about itself: its chips, its picture and its spoken name. */
import { layoutForm } from "../board/layout";
import { heldBySickness } from "../logic/combat";
import type { CardView } from "./types";

/** Why a card or a player is lit while something is being chosen. */
export type Mark = "candidate" | "chosen" | "paying";

const MARKS: Record<Mark, string> = { candidate: "can be chosen", chosen: "chosen", paying: "will pay" };

export const SEEN_BY_OPPONENT = "Your opponent has seen this card";

export interface CardFlags {
  /** In our hand and known to the opponent. */
  seenByOpponent?: boolean;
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
  if (onBoard && heldBySickness(card) && isCreature(card)) add("plain", "Sick", "zz");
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
    flags.seenByOpponent && SEEN_BY_OPPONENT,
    flags.mark && MARKS[flags.mark],
  ];
  return parts.filter(Boolean).join(", ");
}

/** The card view's picture in another size; views link only the board's sizes. */
export function pictureUrl(card: CardView, size: PictureSize): string | null {
  const url = size === "art_crop" ? (card.art_crop ?? card.image) : card.image;
  return url ? url.replace(/size=[a-z_]+/, `size=${size}`) : null;
}

/** Whether the card's own picture says the name the card goes by: not so for a
 * face-down card, or one that has become a copy of another. */
export function printsName(card: CardView): boolean {
  const printed = card.card_name ?? card.name;
  const copy = card.status?.is_copy && !card.status.token;
  return card.face_up && !copy && [printed, ...printed.split(" // ")].includes(card.name);
}

/** The one letter size of every name strip: on a phone that of the small
 * buttons, on larger screens a little more as the table grows. */
export function nameSize(width = innerWidth, height = innerHeight): number {
  if (layoutForm(width, height).startsWith("phone")) return 8;
  const unit = Math.max(11, Math.min(32, Math.min(width, height) / 72));
  return Math.max(9, Math.min(16, Math.round(unit * 0.6)));
}

export type Measure = (text: string) => number;

/** The name on at most `lines` lines of `room` pixels: whole if it can be, else
 * the part before a comma, else cut at the end of a line, where CSS puts dots. */
export function fitName(name: string, room: number, lines: 1 | 2, measure: Measure): string[] {
  const short = name.split(",")[0];
  const fits = (text: string) => measure(text) <= room;
  // a line breaks after a space or a hyphen
  const parts = (text: string) => text.match(/[^ -]*[ -]|[^ -]+$/g) ?? [text];
  const split = (words: string[], at: number) => [words.slice(0, at), words.slice(at)].map((part) => part.join("").trim());
  for (const text of [name, short]) {
    if (fits(text)) return [text];
    const words = parts(text);
    for (let at = words.length - 1; lines > 1 && at > 0; at--) {
      const found = split(words, at);
      if (found.every(fits)) return found;
    }
  }
  const words = parts(short);
  if (lines === 1 || words.length === 1) return [short];
  let at = 1;
  while (at < words.length - 1 && fits(split(words, at + 1)[0])) at++;
  return split(words, at);
}

/** `fitName` for a card too small to clip: every line fits, by breaking a word
 * with a hyphen, and dots only where the name is too long for that. */
export function knownName(name: string, room: number, most: 1 | 2, measure: Measure): string[] {
  const fits = (text: string) => measure(text) <= room;
  const found = fitName(name, room, most, measure);
  if (found.every(fits)) return found;
  const text = name.split(",")[0];
  const cut = (rest: string) => {
    if (fits(rest)) return rest;
    let at = rest.length;
    while (at && !fits(`${rest.slice(0, at).trimEnd()}...`)) at--;
    return `${rest.slice(0, at).trimEnd()}...`;
  };
  if (most === 1) return [cut(text)];
  // the longest first line that ends in the middle of a word and leaves the rest whole
  for (let at = text.length - 2; at > 2; at--) {
    const lines = [`${text.slice(0, at)}-`, text.slice(at)];
    if (/\p{L}{3}$/u.test(text.slice(0, at)) && /^\p{L}{2}/u.test(lines[1]) && lines.every(fits)) return lines;
  }
  // else at a word border, or through a first word too long by itself
  let at = text.length - 1;
  while (at && !(/[ -]/.test(text[at - 1]) && fits(text.slice(0, at).trimEnd()))) at--;
  if (at) return [text.slice(0, at).trimEnd(), cut(text.slice(at))];
  at = text.length - 2;
  while (at > 1 && !fits(`${text.slice(0, at)}-`)) at--;
  return [`${text.slice(0, at)}-`, cut(text.slice(at))];
}

const widths = new Map<string, number>();
let pen: CanvasRenderingContext2D | null = null;

/** The width of a text in the name strip's letters. */
export function measureName(size: number): Measure {
  return (text) => {
    // without a canvas (tests) a letter of an ordinary width
    if (typeof CanvasRenderingContext2D === "undefined") return text.length * size * 0.55;
    const key = `${size} ${text}`;
    let width = widths.get(key);
    if (width === undefined) {
      pen ??= document.createElement("canvas").getContext("2d")!;
      pen.font = `600 ${size}px ${getComputedStyle(document.body).fontFamily}`;
      width = pen.measureText(text).width;
      widths.set(key, width);
    }
    return width;
  };
}
