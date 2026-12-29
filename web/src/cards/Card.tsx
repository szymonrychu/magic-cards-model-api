import { useState, type CSSProperties } from "react";
import { accessibleName, chips, cornerCounter, fitting, fitName, measureName, nameSize, pictureUrl, powerChange, type CardFlags, type Measure, type PictureSize } from "./describe";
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
}

/** A picture that steps down to the next source, then gives way to the drawn card. */
function Picture({ sources, className }: { sources: (string | null)[]; className: string }) {
  const urls = sources.filter((url): url is string => !!url);
  const [failed, setFailed] = useState<string[]>([]);
  const url = urls.find((candidate) => !failed.includes(candidate));
  return url ? (
    <img className={className} src={url} alt="" draggable={false} onError={() => setFailed([...failed, url])} />
  ) : null;
}

export function CardBack({ width, height, style }: { width: number; height: number; style?: CSSProperties }) {
  return <span className="card-back" aria-hidden="true" style={{ width, height, ...style }} />;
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

/** The width from which the name a card prints can be read. */
const NAME_READS_AT = 180;

export function Card({ card, width, height, face, flags = {}, style, size = "normal", onActivate, tucked, visible }: CardProps) {
  const hidden = !card.face_up;
  const small = width < 90;
  // capped, so that a large preview is not covered more than a card on the board
  const font = Math.max(8, Math.min(16, Math.round(width * 0.11)));
  // as many as fit between the name and the power and toughness
  const marks = chips(card, flags);
  const corner = cornerCounter(card);
  const change = powerChange(card);
  // the next card hides the printed plate, or our name strip lies on it
  const covered = visible !== undefined && !tucked;
  // every creature, whatever its picture prints and however it is turned
  const showStats = card.power != null;
  // a whole card drawn this small cannot be read: it carries our name strip too
  const unread = face === "tile" || width < NAME_READS_AT;
  // The next card covers the right side of a tapped one, which is where the top
  // of a card turns to, so a name strip goes to the bottom, above the line that
  // names the artist.
  const turned = card.tapped && !tucked && (unread || covered);
  const statsHeight = showStats || corner ? Math.ceil(font * 1.6) + 2 : 0;
  const nameBottom = face === "tile" ? 0 : Math.ceil(height * 0.08);
  const plate = Math.max(String(card.power ?? "").length + String(card.toughness ?? "").length + 1, card.damage ? String(card.damage).length + 1 : 0);
  // power and toughness beside the damage, if the card is wide enough for both
  const plateSize = Math.max(10, font * 1.2);
  const both = (String(card.power ?? "").length + String(card.toughness ?? "").length + 1 + String(card.damage ?? "").length + 1) * plateSize * CHAR + plateSize + 6;
  const wide = showStats && !!card.damage && both > width * 0.96 - 2;
  // a covered card stacks its damage and its power and toughness at the left
  const statRows = wide || (covered && !turned && card.damage) ? 2 : 1;
  const title = hidden ? card.card_name : card.name;
  const letters = nameSize();
  const line = nameLine();
  const measure = measureName(letters);
  // A tucked card shows only its top edge. Else two lines take no room that the
  // power and toughness or a chip needs: a turned card has less, a covered one
  // only what the next card leaves in sight.
  const two = nameBottom + 2 * line + 2 + statRows * statsHeight;
  const chip = marks.length ? font * 1.3 : 0;
  const most = !tucked && two + chip <= height * (turned ? 0.74 : 0.97) && (!(turned && covered) || two <= visible) ? 2 : 1;
  // the card's border, the strip's 96% and its padding
  const room = Math.floor((width - 2) * 0.96 - 2);
  let lines = title ? fitName(title, room, most, measure) : [];
  let stripWidth: number | undefined;
  if (title && covered && !turned) {
    const part = Math.floor(visible - (width - 2) * 0.02 - 1);
    const narrow = fitName(title, part - 2, most, measure);
    if (shown(narrow, part - 2, measure) > shown(lines, part - 2, measure)) {
      lines = narrow;
      stripWidth = part;
    }
  }
  const nameHeight = Math.max(1, lines.length) * line + 2;
  const above = nameBottom + nameHeight + statRows * statsHeight;
  const chipsBelow = turned && covered;
  const stacked = covered && !turned ? height * 0.72 - statRows * statsHeight : height * 0.5;
  // upright chips start below a strip at the top
  const chipsFrom = height * (face === "tile" ? 0.26 : 0.16);
  const chipsTop = unread && !turned ? Math.max(chipsFrom, Math.ceil(height * 0.03) + nameHeight + 1) : chipsFrom;
  const under = chipsTop > chipsFrom || wide ? height - chipsTop - statRows * statsHeight : height;
  const space = chipsBelow ? visible - above : turned ? height * 0.74 - above : Math.min(height * 0.5, stacked, under);
  // with no line left above, the chips share the one of power and toughness
  const shared = chipsBelow && space < font * 1.3 + 2;
  const chipRoom = Math.max(1, Math.min(small ? 3 : 5, Math.floor(space / (font * 1.3))));
  // Left of the card above an upright covered one: the boxes bound its chips and
  // plate whatever the font, and the widths below only choose what reads whole.
  const inSight = covered && !turned ? visible - Math.ceil(width * 0.03) - 2 : undefined;
  // one plate alone never leaves its card either
  const plateRoom = inSight ?? Math.floor(width * 0.96) - 2;
  const plateFont = Math.max(8, Math.min(plateSize, (plateRoom - 6) / (plate * CHAR)));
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
  ]
    .filter(Boolean)
    .join(" ");
  const strip = (
    <span className="card-name" style={{ fontSize: letters, lineHeight: `${line}px`, width: stripWidth, ...(turned && { top: "auto", bottom: nameBottom }) }}>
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
      data-testid={`card-${card.id}`}
      data-card-id={card.id}
      onClick={() => !flags.phased && onActivate?.(card.id)}
    >
      {hidden ? (
        <span className="card-face card-face-down">
          {title ? strip : null}
          <span className="card-text">Face down</span>
        </span>
      ) : (
        <span className="card-face">
          <span className="card-drawn">
            {!(unread || turned) && (
              <span className="card-drawn-name" style={{ fontSize: Math.max(9, Math.min(16, Math.round(width * 0.09))) }}>
                {card.name}
              </span>
            )}
          </span>
          <Picture
            key={card.id}
            className="card-picture"
            sources={
              face === "tile"
                ? [pictureUrl(card, "art_crop")]
                : [pictureUrl(card, size), pictureUrl(card, "normal")]
            }
          />
          {(unread || turned) && strip}
        </span>
      )}
      {marks.length > 0 && (
        <span
          className={`card-chips${chipsBelow ? " is-below" : ""}${shared ? " is-shared" : ""}`}
          style={chipsBelow ? { bottom: shared ? above - statsHeight : above } : { top: chipsTop, maxWidth: inSight }}
        >
          {fitting(marks, chipRoom, (chip) => {
            const words = small ? [chip.short] : [chip.text, chip.short];
            if (!covered || chipsBelow) return words[0];
            // an upright covered card: only what fits left of the card above it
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
          style={turned ? { bottom: nameBottom + nameHeight, fontSize: plateFont } : { maxWidth: inSight, fontSize: plateFont }}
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
