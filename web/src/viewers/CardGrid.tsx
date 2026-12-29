/** The one component behind the viewer and the card picker: groups with counts
 * and a filter. With `picked` and `onToggle` it picks, numbering the cards in
 * the order they were picked. */
import { useState } from "react";
import { Card } from "../cards/Card";
import { accessibleName } from "../cards/describe";
import { useZoom } from "./Zoom";
import { fit } from "./fit";
import { group, matches, typesOf, type Group, type Item } from "./model";
import { useCardRoom } from "./useFit";
import "./viewers.css";

export function Tile({ item, width, phone, count = 1 }: { item: Item; width: number; phone: boolean; count?: number }) {
  if (!item.card) {
    return (
      <span className="tile-text" style={{ width: width * TEXT, minHeight: width * 0.8 }}>
        <b>{item.name}</b> {item.text}
      </span>
    );
  }
  const height = Math.round(width * (phone ? 1.25 : 88 / 63));
  return (
    <span className="tile-card" style={{ width, height }} inert>
      <Card card={item.card} width={width} height={height} face={phone ? "tile" : "whole"} />
      {/* the badge of the board's piles, clear of the name and of the stats */}
      {count > 1 && (
        <span className="card-count" style={{ fontSize: Math.max(10, Math.round(width * 0.14)) }}>
          x{count}
        </span>
      )}
    </span>
  );
}

/** A tile with no card is this many cards wide. */
export const TEXT = 1.6;
const GAP = 8;
const FILTER = 48;
const NOTE = 18;

const label = (item: Item) => (item.card ? accessibleName(item.card) : [item.name, item.text].filter(Boolean).join(", "));

export interface CardGridProps {
  items: Item[];
  picked?: string[];
  onToggle?: (id: string) => void;
  /** Hide the filter, for a handful of cards. */
  plain?: boolean;
  /** Sized from outside, where several grids share one room. */
  size?: { width: number; columns: number; cell: number };
}

export function CardGrid({ items, picked = [], onToggle, plain, size }: CardGridProps) {
  const room = useCardRoom();
  const zoom = useZoom();
  const [name, setName] = useState("");
  const [type, setType] = useState("");
  const types = typesOf(items);
  const shown = group(items.filter((item) => matches(item, name, type)));
  // said only when the list holds both players' cards
  const both = items.some((i) => i.mine === true) && items.some((i) => i.mine === false);
  // by all the cards, so that typing in the filter does not resize the window
  const all = group(items);
  const lane = { count: all.length, scale: items.some((i) => !i.card) ? TEXT : 1, below: both || items.some((i) => i.note) ? NOTE : 0 };
  const fitted = (less: number) => fit([lane], room.boxes.map((b) => ({ w: b.w - GAP, h: b.h - GAP - less })), { ...room, gap: GAP });
  let filtered = !plain && items.length > 4;
  let own = fitted(filtered ? FILTER : 0);
  // the filter gives its room up where that brings every card into sight
  if (filtered && own.scrolls && !fitted(0).scrolls) [filtered, own] = [false, fitted(0)];
  const { width, columns, cell } = size ?? { width: own.width, columns: own.columns[0], cell: own.cells[0] };
  const whose = (item: Item) => (both && item.mine !== undefined ? (item.mine ? "yours" : "theirs") : "");

  const tile = (g: Group) => {
    const chosen = g.items.filter((i) => picked.includes(i.id));
    const next = g.items.find((i) => !picked.includes(i.id)) ?? chosen.at(-1)!;
    const numbers = chosen.map((i) => picked.indexOf(i.id) + 1).sort((a, b) => a - b);
    const words = [
      label(g.items[0]),
      whose(g.items[0]),
      g.count > 1 ? `${g.count} of them` : "",
      g.items[0].note ?? "",
      numbers.length ? `picked ${numbers.join(" and ")}` : "",
    ]
      .filter(Boolean)
      .join(", ");
    return (
      <li key={g.key} className="tile" {...zoom.bind(g.items[0].card)}>
        <Tile item={g.items[0]} width={width} phone={room.phone} count={g.count} />
        {onToggle ? (
          <button
            type="button"
            className="tile-hit"
            data-pick
            data-card-id={next.id}
            aria-pressed={chosen.length > 0}
            aria-label={words}
            onClick={() => onToggle(next.id)}
          >
            {numbers.length > 0 && <span className="tile-order">{numbers.join(" ")}</span>}
          </button>
        ) : (
          <span className="tile-hit" role="img" aria-label={words} />
        )}
        {onToggle && chosen.length > 0 && chosen.length < g.items.length && (
          <button type="button" className="tile-less" aria-label={`Unpick one ${g.items[0].name}`} onClick={() => onToggle(chosen.at(-1)!.id)}>
            -
          </button>
        )}
        {whose(g.items[0]) && <span className="tile-note">{whose(g.items[0])}</span>}
        {g.items[0].note && <span className="tile-note">{g.items[0].note}</span>}
      </li>
    );
  };

  return (
    <div className="grid-box">
      {filtered && (
        <div className="grid-filter">
          <input type="search" placeholder="Filter by name" aria-label="Filter by name" value={name} onChange={(e) => setName(e.target.value)} />
          {types.length > 1 && (
            <select aria-label="Filter by type" value={type} onChange={(e) => setType(e.target.value)}>
              <option value="">All types</option>
              {types.map((t) => (
                <option key={t}>{t}</option>
              ))}
            </select>
          )}
        </div>
      )}
      {shown.length ? (
        <ul
          className="grid"
          style={{ gridTemplateColumns: `repeat(${columns}, ${cell}px)`, maxHeight: !size && own.scrolls ? own.h + GAP : undefined }}
        >
          {shown.map(tile)}
        </ul>
      ) : (
        <p className="grid-empty">No cards</p>
      )}
      {zoom.view}
    </div>
  );
}
