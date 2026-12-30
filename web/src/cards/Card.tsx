import { useEffect, useRef, useState, type CSSProperties } from "react";
import { accessibleName, SEEN_BY_OPPONENT, chips, cornerCounter, fitting, fitName, measureName, nameSize, pictureUrl, powerChange, printsName, type CardFlags, type Measure, type PictureSize } from "./describe";
import type { CardView } from "./types";
import "./cards.css";

export type Face = "tile" | "whole";

/** A generous character width, in ems, for any normal system font. */
const CHAR = 0.75;

export interface CardProps {
  card: CardView;
  width: number;
  height: number;
  face: Face;
  flags?: CardFlags;
  style?: CSSProperties;
  /** The picture of a whole card; the preview asks for `large`. */
  size?: PictureSize;
  onActivate?: (id: string) => void;
  /** Lies behind another card, which leaves only its top edge in sight. */
  tucked?: boolean;
  /** When the next card covers its right side: the width left in sight. */
  visible?: number;
  /** When the card before covers its left side on the table: the width of it
   * out of sight, which of a tapped card is its bottom. */
  hidden?: number;
}

/** Waits after a picture's failures; past them only `online` or a return to the page asks again. */
const RETRIES = [1000, 4000, 15000];

/** A picture that steps down to the next source, then gives way to the drawn card. */
function Picture({ sources, className, onLoad }: { sources: (string | null)[]; className: string; onLoad: (url: string) => void }) {
  const urls = sources.filter((url): url is string => !!url);
  const [failed, setFailed] = useState<string[]>([]);
  const [shown, setShown] = useState<string | null>(null);
  const tries = useRef(new Map<string, number>());
  // from the state, so that an effect run again (StrictMode) sets the timers anew
  useEffect(() => {
    const timers = failed.map((url) => {
      const wait = RETRIES[tries.current.get(url)! - 1];
      return wait === undefined ? undefined : setTimeout(() => setFailed((now) => now.filter((other) => other !== url)), wait);
    });
    return () => timers.forEach(clearTimeout);
  }, [failed]);
  useEffect(() => {
    const again = () => {
      if (document.visibilityState !== "visible") return;
      tries.current.clear();
      setFailed((now) => (now.length ? [] : now));
    };
    addEventListener("online", again);
    document.addEventListener("visibilitychange", again);
    return () => {
      removeEventListener("online", again);
      document.removeEventListener("visibilitychange", again);
    };
  }, []);
  const fail = (url: string) => {
    tries.current.set(url, (tries.current.get(url) ?? 0) + 1);
    setFailed((now) => [...now, url]);
  };
  const next = urls.find((candidate) => !failed.includes(candidate));
  // stays under a better source that is asked again, until that one has loaded
  const held = shown && shown !== next && urls.includes(shown) ? shown : null;
  return (
    <>
      {[held, next].map(
        (url) =>
          url && (
            <img
              key={url}
              className={className}
              src={url}
              alt=""
              draggable={false}
              onLoad={() => {
                setShown(url);
                onLoad(url);
              }}
              onError={() => fail(url)}
            />
          ),
      )}
    </>
  );
}

export function CardBack({ width, height, style }: { width: number; height: number; style?: CSSProperties }) {
  return <span className="card-back" aria-hidden="true" style={{ width, height, ...style }} />;
}

export function Eye() {
  return (
    <svg className="card-eye" viewBox="0 0 24 24" aria-hidden="true">
      <circle cx="12" cy="12" r="11" />
      <path d="M4 12c2-4 5-6 8-6s6 2 8 6c-2 4-5 6-8 6s-6-2-8-6z" />
      <circle className="card-eye-pupil" cx="12" cy="12" r="2.8" />
    </svg>
  );
}

/** `fitName`, but a single word too wide for so small a card is broken. */
function knownName(name: string, room: number, most: 1 | 2, measure: Measure): string[] {
  const lines = fitName(name, room, most, measure);
  const [word] = lines;
  if (most === 1 || lines.length > 1 || word.includes(" ") || measure(word) <= room) return lines;
  let at = word.length - 3;
  while (at > 3 && measure(`${word.slice(0, at)}-`) > room) at--;
  return [`${word.slice(0, at)}-`, word.slice(at)];
}

/** A card of their hand we have seen: a small card, its name over its art. */
export function KnownCard({ card, width, height, style, flags = {}, onActivate }: Pick<CardProps, "card" | "width" | "height" | "style" | "flags" | "onActivate">) {
  const line = nameLine();
  const fitted = (size: number) => knownName(card.name, width - 4, height >= line * 2 + 4 ? 2 : 1, measureName(size));
  let letters = nameSize();
  let lines = fitted(letters);
  // one size down where the table's letters are large and a word just misses
  if (letters > 8 && lines.some((text) => measureName(letters)(text) > width - 4)) lines = fitted(--letters);
  return (
    <button
      type="button"
      className={`card known-card${flags.mark ? ` is-${flags.mark}` : ""}`}
      style={{ width, height, ...style }}
      aria-label={accessibleName(card, flags)}
      data-testid={`card-${card.id}`}
      data-card-id={card.id}
      onClick={() => onActivate?.(card.id)}
    >
      <span className="card-face">
        <span className="card-drawn" />
        <Picture key={card.id} className="card-picture" sources={[pictureUrl(card, "art_crop")]} onLoad={() => {}} />
        <span className="known-name" style={{ fontSize: letters, lineHeight: `${line}px` }}>
          {lines.map((text, i) => (
            <span key={i} className="card-name-line">
              {text}{text.endsWith("-") ? "" : " "}
            </span>
          ))}
        </span>
      </span>
    </button>
  );
}

/** How many letters of the lines show in `room` pixels. */
function shown(lines: string[], room: number, measure: Measure): number {
  return lines.reduce((sum, line) => {
    let length = line.length;
    while (length && measure(line.slice(0, length)) > room) length--;
    return sum + length;
  }, 0);
}

/** The height of one line of a name strip. */
export const nameLine = () => Math.ceil(nameSize() * 1.15);

export function Card({ card, width, height, face, flags = {}, style, size = "normal", onActivate, tucked, visible, hidden: behind = 0 }: CardProps) {
  const faceDown = !card.face_up;
  const small = width < 90;
  // capped, so that a large preview is not covered more than a card on the board
  const font = Math.max(8, Math.min(16, Math.round(width * 0.11)));
  // as many as fit between the name and the power and toughness
  const marks = chips(card, flags);
  const corner = cornerCounter(card);
  const change = powerChange(card);
  // the next card hides the printed plate
  const covered = visible !== undefined && !tucked && !card.tapped;
  // the card before lies on an upright card's left side, on a tapped one's bottom
  const lo = card.tapped ? 0 : behind;
  const cut = card.tapped && !tucked ? behind : 0;
  // across, only this much of the card is in sight
  const span = (covered ? visible : width) - lo;
  const narrow = span < width;
  // every creature, whatever its picture prints and however it is turned
  const showStats = card.power != null;
  const sources =
    face === "tile" ? [pictureUrl(card, "art_crop")] : [pictureUrl(card, size), pictureUrl(card, "normal")];
  const [loaded, setLoaded] = useState<string | null>(null);
  // once a whole picture is there its name stands for our strip, unless a card lies on it
  const printed = face === "whole" && !lo && printsName(card) && !!loaded && sources.includes(loaded);
  const statsHeight = showStats || corner ? Math.ceil(font * 1.6) + 2 : 0;
  const plate = Math.max(String(card.power ?? "").length + String(card.toughness ?? "").length + 1, card.damage ? String(card.damage).length + 1 : 0);
  // power and toughness beside the damage, if the card is wide enough for both
  const plateSize = Math.max(10, font * 1.2);
  const both = (String(card.power ?? "").length + String(card.toughness ?? "").length + 1 + String(card.damage ?? "").length + 1) * plateSize * CHAR + plateSize + 6;
  const wide = showStats && !!card.damage && both > width * 0.96 - 2;
  // a covered card stacks its damage and its power and toughness at the left
  const statRows = wide || (covered && card.damage) ? 2 : 1;
  const title = card.face_up ? card.name : card.card_name;
  const letters = nameSize();
  const line = nameLine();
  const measure = measureName(letters);
  // A tucked card shows only its top edge. Else two lines take no room that the
  // power and toughness or a chip needs.
  const chip = marks.length ? font * 1.3 : 0;
  const most = !tucked && height * 0.03 + line * 2 + 4 + statRows * statsHeight + chip + cut <= height ? 2 : 1;
  // the card's border, the strip's 96% and its padding
  let lines = title ? fitName(title, Math.floor((width - 2) * 0.96 - 2), most, measure) : [];
  // where the strip lies when not across the whole card
  let place: { left?: number; width: number } | undefined;
  if (title && lo) {
    place = { left: lo, width: span };
    lines = fitName(title, span - 4, most, measure);
  } else if (title && covered) {
    const seen = Math.floor(visible - (width - 2) * 0.02 - 1);
    const short = fitName(title, seen - 2, most, measure);
    if (shown(short, seen - 2, measure) > shown(lines, seen - 2, measure)) {
      lines = short;
      place = { width: seen };
    }
  }
  const nameHeight = Math.max(1, lines.length) * line + 2;
  // upright chips start below the strip
  const chipsFrom = height * (face === "tile" ? 0.26 : 0.16);
  const chipsTop = !printed ? Math.max(chipsFrom, Math.ceil(height * 0.03) + nameHeight + 1) : chipsFrom;
  const under = face === "whole" || chipsTop > chipsFrom || wide || cut ? height - cut - chipsTop - statRows * statsHeight : height;
  const space = Math.min(height * 0.5, covered ? height * 0.72 - statRows * statsHeight : height * 0.5, under);
  // with no line left above the covered part, the chips share the one of power and toughness
  const shared = cut > 0 && space < font * 1.3;
  const chipRoom = Math.max(1, Math.min(small ? 3 : 5, Math.floor(space / (font * 1.3))));
  // The boxes bound a covered card's chips and plate whatever the font, and the
  // widths below only choose what reads whole.
  const inSight = narrow ? span - Math.ceil(width * 0.03) - 2 : undefined;
  // one plate alone never leaves its card either
  const plateRoom = inSight ?? Math.floor(width * 0.96) - 2;
  const plateFont = Math.max(8, Math.min(plateSize, (plateRoom - 6) / (plate * CHAR)));
  // above what the card before covers, and on a whole card above the artist line
  const foot = cut ? Math.max(cut + 1, face === "tile" ? 0 : Math.ceil(height * 0.08)) : undefined;
  const classes = [
    "card",
    `card-${face}`,
    card.tapped && "is-tapped",
    flags.phased && "is-phased",
    flags.attacking && "is-attacking",
    flags.blocking && "is-blocking",
    flags.playable && "is-playable",
    flags.mark && `is-${flags.mark}`,
    tucked && "is-tucked",
    covered && "is-covered",
    printed && "is-printed",
  ]
    .filter(Boolean)
    .join(" ");
  const strip = (
    <span className="card-name" style={{ fontSize: letters, lineHeight: `${line}px`, ...(place && { width: place.width, ...(place.left && { left: place.left }) }) }}>
      {lines.map((text, i) => (
        <span key={i} className="card-name-line">
          {text}{text.endsWith("-") ? "" : " "}
        </span>
      ))}
    </span>
  );
  return (
    <button
      type="button"
      className={classes}
      style={{ width, height, fontSize: font, ...style }}
      aria-label={accessibleName(card, flags)}
      aria-disabled={flags.phased || undefined}
      title={flags.seenByOpponent ? SEEN_BY_OPPONENT : undefined}
      data-testid={`card-${card.id}`}
      data-card-id={card.id}
      onClick={() => !flags.phased && onActivate?.(card.id)}
    >
      {faceDown ? (
        <span className="card-face card-face-down">
          {title ? strip : null}
          <span className="card-text">Face down</span>
        </span>
      ) : (
        <span className="card-face">
          <span className="card-drawn" />
          <Picture key={card.id} className="card-picture" sources={sources} onLoad={setLoaded} />
          {!printed && strip}
        </span>
      )}
      {(marks.length > 0 || flags.seenByOpponent) && (
        <span
          className={`card-chips${shared ? " is-shared" : ""}`}
          style={shared ? { bottom: foot } : { top: chipsTop, maxWidth: inSight, ...(lo && { left: lo + 1 }) }}
        >
          {flags.seenByOpponent && <Eye />}
          {fitting(marks, flags.seenByOpponent ? Math.max(1, chipRoom - 1) : chipRoom, (chip) => {
            const words = small ? [chip.short] : [chip.text, chip.short];
            if (!narrow) return words[0];
            // a covered card: only what fits in the part in sight
            return words.find((word) => (word.length * CHAR + 0.9) * font <= inSight!) ?? null;
          }).map((chip) => (
            <span key={chip.text} className={`chip chip-${chip.tone}`}>
              {chip.text}
            </span>
          ))}
        </span>
      )}
      {(showStats || corner) && (
        <span
          className={`card-stats${wide ? " is-stacked" : ""}`}
          style={{ maxWidth: inSight, fontSize: plateFont, bottom: foot, ...(covered && lo && { left: lo + 2 }) }}
        >
          {corner ? (
            <b className="card-corner">{corner.value}</b>
          ) : (
            <b>
              <span className={change.power && `is-${change.power}`}>{card.power}</span>/
              <span className={change.toughness && `is-${change.toughness}`}>{card.toughness}</span>
            </b>
          )}
          {card.damage ? <b className="card-damage">-{card.damage}</b> : null}
        </span>
      )}
    </button>
  );
}
