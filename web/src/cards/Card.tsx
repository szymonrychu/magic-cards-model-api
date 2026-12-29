import { useState, type CSSProperties } from "react";
import { accessibleName, chips, cornerCounter, fitting, pictureUrl, powerChange, tileName, type CardFlags, type PictureSize } from "./describe";
import type { CardView } from "./types";
import "./cards.css";

export type Face = "tile" | "whole";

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

export function Card({ card, width, height, face, flags = {}, style, size = "normal", onActivate, tucked, visible }: CardProps) {
  const hidden = !card.face_up;
  const small = width < 90;
  const font = Math.max(8, Math.round(width * 0.11));
  // as many as fit between the name and the power and toughness
  const marks = chips(card, flags);
  const corner = cornerCounter(card);
  const change = powerChange(card);
  const showStats =
    card.power != null && (face === "tile" || hidden || change.power || change.toughness || card.damage);
  const fitted = tileName(card.name, width);
  // our strip on a whole card stays small beside what the card prints itself
  const name = face === "tile" ? fitted : { ...fitted, size: Math.min(fitted.size, Math.max(9, Math.round(width * 0.09))) };
  // The next card covers the right side of a tapped one, which is where the top
  // of a card turns to. A tile's name goes to the bottom whenever it is tapped; a
  // whole card gets a name strip and its chips there only when it is covered,
  // above the line that names the artist.
  const covered = visible !== undefined && !tucked;
  const turned = card.tapped && !tucked && (face === "tile" || covered);
  const nameHeight = Math.ceil(name.size * 1.15) + 2;
  const statsHeight = showStats || corner ? Math.ceil(font * 1.6) + 2 : 0;
  const nameBottom = face === "tile" ? 0 : Math.ceil(height * 0.08);
  const above = nameBottom + nameHeight + statsHeight;
  const chipsBelow = turned && covered;
  const space = chipsBelow ? visible - above : turned ? height * 0.74 - above : height * 0.5;
  // with no line left above, the chips share the one of power and toughness
  const shared = chipsBelow && space < font * 1.3;
  const room = Math.max(1, Math.min(small ? 3 : 5, Math.floor(space / (font * 1.3))));
  const classes = [
    "card",
    `card-${face}`,
    card.tapped && "is-tapped",
    flags.phased && "is-phased",
    flags.attacking && "is-attacking",
    flags.blocking && "is-blocking",
    flags.playable && "is-playable",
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
            <span className="card-name" style={{ fontSize: tileName(card.card_name, width).size }}>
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
          {(face === "tile" || turned) && (
            <span className="card-name" style={{ fontSize: name.size, ...(turned && { top: "auto", bottom: nameBottom }) }}>
              {name.text}
            </span>
          )}
        </span>
      )}
      {marks.length > 0 && (
        <span
          className={`card-chips${chipsBelow ? " is-below" : ""}${shared ? " is-shared" : ""}`}
          style={chipsBelow ? { bottom: shared ? above - statsHeight : above } : { top: face === "tile" ? "26%" : "16%" }}
        >
          {fitting(marks, room).map((chip) => (
            <span key={chip.text} className={`chip chip-${chip.tone}`}>
              {small ? chip.short : chip.text}
            </span>
          ))}
        </span>
      )}
      {(showStats || corner) && (
        <span className="card-stats" style={turned ? { bottom: nameBottom + nameHeight } : undefined}>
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
