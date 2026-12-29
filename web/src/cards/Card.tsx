import { useState, type CSSProperties } from "react";
import { accessibleName, chips, cornerCounter, fitting, pictureUrl, powerChange, tileName, type CardFlags, type PictureSize } from "./describe";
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
  const fitted = tileName(card.name, width);
  // our strip on a whole card stays small beside what the card prints itself
  const name = face === "tile" ? fitted : { ...fitted, size: Math.min(fitted.size, Math.max(9, Math.round(width * 0.09))) };
  // The next card covers the right side of a tapped one, which is where the top
  // of a card turns to, so a name strip goes to the bottom, above the line that
  // names the artist.
  const turned = card.tapped && !tucked && (unread || covered);
  const nameHeight = Math.ceil(name.size * 1.15) + 2;
  const statsHeight = showStats || corner ? Math.ceil(font * 1.6) + 2 : 0;
  const nameBottom = face === "tile" ? 0 : Math.ceil(height * 0.08);
  const above = nameBottom + nameHeight + statsHeight;
  const chipsBelow = turned && covered;
  // a covered card stacks its damage over its power and toughness at the left
  const stacked = covered && !turned ? height * 0.72 - (card.damage ? 2 : 1) * statsHeight : height * 0.5;
  const space = chipsBelow ? visible - above : turned ? height * 0.74 - above : Math.min(height * 0.5, stacked);
  // with no line left above, the chips share the one of power and toughness
  const shared = chipsBelow && space < font * 1.3 + 2;
  const room = Math.max(1, Math.min(small ? 3 : 5, Math.floor(space / (font * 1.3))));
  // Left of the card above an upright covered one: the boxes bound its chips and
  // plate whatever the font, and the widths below only choose what reads whole.
  const inSight = covered && !turned ? visible - Math.ceil(width * 0.03) - 2 : undefined;
  const plate = Math.max(String(card.power ?? "").length + String(card.toughness ?? "").length + 1, card.damage ? String(card.damage).length + 1 : 0);
  const plateFont =
    inSight === undefined ? undefined : Math.max(8, Math.min(Math.max(10, font * 1.2), (inSight - 6) / (plate * CHAR)));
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
          {card.card_name ? (
            <span
              className="card-name"
              style={{ fontSize: tileName(card.card_name, width).size, ...(turned && { top: "auto", bottom: nameBottom }) }}
            >
              {tileName(card.card_name, width).text}
            </span>
          ) : null}
          <span className="card-text">Face down</span>
        </span>
      ) : (
        <span className="card-face">
          <span className="card-drawn">
            <span className="card-drawn-name" style={{ fontSize: name.size }}>
              {name.text}
            </span>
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
          {(unread || turned) && (
            <span className="card-name" style={{ fontSize: name.size, ...(turned && { top: "auto", bottom: nameBottom }) }}>
              {name.text}
            </span>
          )}
        </span>
      )}
      {marks.length > 0 && (
        <span
          className={`card-chips${chipsBelow ? " is-below" : ""}${shared ? " is-shared" : ""}`}
          style={chipsBelow ? { bottom: shared ? above - statsHeight : above } : { top: face === "tile" ? "26%" : "16%", maxWidth: inSight }}
        >
          {fitting(marks, room, (chip) => {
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
          className="card-stats"
          style={turned ? { bottom: nameBottom + nameHeight } : { maxWidth: inSight, fontSize: plateFont }}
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
