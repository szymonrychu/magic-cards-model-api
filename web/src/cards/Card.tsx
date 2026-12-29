import { useState, type CSSProperties } from "react";
import { accessibleName, chips, cornerCounter, pictureUrl, powerChange, tileName, type CardFlags, type PictureSize } from "./describe";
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

export function Card({ card, width, height, face, flags = {}, style, size = "normal", onActivate, tucked }: CardProps) {
  const hidden = !card.face_up;
  const small = width < 90;
  const font = Math.max(8, Math.round(width * 0.11));
  // as many as fit between the name and the power and toughness
  const marks = hidden && !card.card_name ? [] : chips(card, flags);
  const corner = cornerCounter(card);
  const change = powerChange(card);
  const showStats =
    card.power != null && (face === "tile" || hidden || change.power || change.toughness || card.damage);
  const name = tileName(card.name, width);
  // The next card covers the right side of a tapped one, which is where the top
  // of a tile turns to: its name goes to the bottom, power and toughness above it.
  const turnedTile = face === "tile" && card.tapped && !tucked;
  const nameHeight = Math.ceil(name.size * 1.15) + 2;
  // as many chips as fit between the name and the power and toughness
  const space = turnedTile ? height * 0.74 - nameHeight - font * 1.5 : height * 0.5;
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
          {face === "tile" && (
            <span className="card-name" style={{ fontSize: name.size }}>
              {name.text}
            </span>
          )}
        </span>
      )}
      {marks.length > 0 && (
        <span className="card-chips" style={{ top: face === "tile" ? "26%" : "16%" }}>
          {marks.slice(0, room).map((chip) => (
            <span key={chip.text} className={`chip chip-${chip.tone}`}>
              {small ? chip.short : chip.text}
            </span>
          ))}
        </span>
      )}
      {(showStats || corner) && (
        <span className="card-stats" style={turnedTile ? { bottom: nameHeight + 2 } : undefined}>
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
