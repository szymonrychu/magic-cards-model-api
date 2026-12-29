/** The one component behind the viewer and the card picker: groups with counts
 * and a filter. With `picked` and `onToggle` it picks, numbering the cards in
 * the order they were picked. */
import { useEffect, useState } from "react";
import { Card } from "../cards/Card";
import { accessibleName } from "../cards/describe";
import { useZoom } from "./Zoom";
import { group, matches, typesOf, type Group, type Item } from "./model";
import "./viewers.css";

export function useTileWidth(): number {
  const measure = () => {
    const narrow = Math.min(innerWidth, innerHeight) < 500;
    // on an upright phone a question has only our lands and hand to stand on
    if (narrow) return innerHeight > innerWidth ? 56 : 72;
    // a low window keeps its cards short, so that they are whole
    return Math.round(Math.max(84, Math.min(260, innerWidth * 0.11, innerHeight * 0.12)));
  };
  const [width, setWidth] = useState(() => (typeof innerWidth === "number" ? measure() : 110));
  useEffect(() => {
    const on = () => setWidth(measure());
    addEventListener("resize", on);
    return () => removeEventListener("resize", on);
  }, []);
  return width;
}

export function Tile({ item, width }: { item: Item; width: number }) {
  if (!item.card) {
    return (
      <span className="tile-text" style={{ width: width * 1.6, minHeight: width * 0.8 }}>
        <b>{item.name}</b> {item.text}
      </span>
    );
  }
  const phone = width < 100;
  const height = Math.round(width * (phone ? 1.25 : 88 / 63));
  return (
    <span className="tile-card" style={{ width, height }} inert>
      <Card card={item.card} width={width} height={height} face={phone ? "tile" : "whole"} />
    </span>
  );
}

const label = (item: Item) => (item.card ? accessibleName(item.card) : [item.name, item.text].filter(Boolean).join(", "));

export interface CardGridProps {
  items: Item[];
  picked?: string[];
  onToggle?: (id: string) => void;
  /** Hide the filter, for a handful of cards. */
  plain?: boolean;
}

export function CardGrid({ items, picked = [], onToggle, plain }: CardGridProps) {
  const width = useTileWidth();
  const zoom = useZoom();
  const [name, setName] = useState("");
  const [type, setType] = useState("");
  const types = typesOf(items);
  const shown = group(items.filter((item) => matches(item, name, type)));
  // said only when the list holds both players' cards
  const both = items.some((i) => i.mine === true) && items.some((i) => i.mine === false);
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
        <Tile item={g.items[0]} width={width} />
        {g.count > 1 && <span className="tile-count" aria-hidden="true">x{g.count}</span>}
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
      {!plain && items.length > 4 && (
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
      {shown.length ? <ul className="grid">{shown.map(tile)}</ul> : <p className="grid-empty">No cards</p>}
      {zoom.view}
    </div>
  );
}
