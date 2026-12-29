/** Cards in one or two lanes, in order. A tap moves a card to the other lane,
 * the small buttons and the arrow keys reorder it, and it can be dragged. */
import { useRef, type KeyboardEvent, type PointerEvent } from "react";
import { Tile, TEXT } from "../viewers/CardGrid";
import { fit } from "../viewers/fit";
import { useCardRoom } from "../viewers/useFit";
import type { Item } from "../viewers/model";
import { useZoom } from "../viewers/Zoom";

export interface Lane {
  key: string;
  label: string;
  ids: string[];
  /** The order of these cards means something. */
  ordered: boolean;
}

const GAP = 6;
const HEAD = 40;
/** The lane's padding and border. */
const SIDE = 12;

export function LaneSorter({ lanes, items, onMove }: { lanes: Lane[]; items: Map<string, Item>; onMove: (id: string, lane: string, index: number) => void }) {
  const room = useCardRoom();
  // what the two buttons under a card take
  const steps = room.phone ? { w: 66, h: 40 } : { w: 80, h: 42 };
  const stepped = (lane: Lane) => lane.ordered && lane.ids.length > 1;
  const size = fit(
    lanes.map((lane) => ({
      count: lane.ids.length,
      scale: lane.ids.some((id) => !items.get(id)?.card) ? TEXT : 1,
      least: stepped(lane) ? steps.w : 0,
      below: stepped(lane) ? steps.h : 0,
    })),
    room.boxes.map((b) => ({ w: b.w, h: b.h - SIDE })),
    { ...room, gap: GAP, side: SIDE, between: 8, head: HEAD },
  );
  const zoom = useZoom();
  const drag = useRef<{ id: string; x: number; y: number; moved: boolean } | null>(null);

  const other = (lane: string) => lanes.find((l) => l.key !== lane)?.key;
  const down = (id: string) => (e: PointerEvent<HTMLButtonElement>) => {
    drag.current = { id, x: e.clientX, y: e.clientY, moved: false };
    e.currentTarget.setPointerCapture?.(e.pointerId);
  };
  const move = (e: PointerEvent) => {
    const d = drag.current;
    if (d && Math.hypot(e.clientX - d.x, e.clientY - d.y) > 10) d.moved = true;
  };
  const up = (e: PointerEvent) => {
    const d = drag.current;
    if (!d?.moved) return;
    const under = document.elementFromPoint(e.clientX, e.clientY);
    const lane = under?.closest<HTMLElement>("[data-lane]");
    if (!lane) return;
    const slot = under?.closest<HTMLElement>("[data-at]");
    onMove(d.id, lane.dataset.lane!, slot ? Number(slot.dataset.at) : lane.querySelectorAll("[data-at]").length);
  };
  // the browser took the finger to scroll
  const cancel = () => (drag.current = null);
  const tap = (id: string, lane: string) => () => {
    const dragged = drag.current?.moved;
    drag.current = null;
    const to = other(lane);
    if (!dragged && to) onMove(id, to, Number.MAX_SAFE_INTEGER);
  };
  const keys = (id: string, lane: Lane, at: number) => (e: KeyboardEvent) => {
    const to = other(lane.key);
    if (e.key === "ArrowLeft" && at > 0) onMove(id, lane.key, at - 1);
    else if (e.key === "ArrowRight" && at < lane.ids.length - 1) onMove(id, lane.key, at + 1);
    else if ((e.key === "ArrowUp" || e.key === "ArrowDown") && to) onMove(id, to, Number.MAX_SAFE_INTEGER);
    else return;
    e.preventDefault();
  };

  return (
    <div className="lanes" style={{ maxHeight: size.scrolls ? size.h + SIDE : undefined }}>
      {lanes.map((lane, n) => (
        <section
          key={lane.key}
          className="lane"
          data-lane={lane.key}
          aria-label={lane.label}
          style={{ width: size.columns[n] * (size.cells[n] + GAP) - GAP + SIDE }}
        >
          <h3>{lane.label}</h3>
          <ol style={{ gridTemplateColumns: `repeat(${size.columns[n]}, ${size.cells[n]}px)` }}>
            {lane.ids.map((id, at) => {
              const item = items.get(id) ?? { id, name: id };
              return (
                <li key={id} data-at={at} {...zoom.bind(item.card)}>
                  <button
                    type="button"
                    className="lane-card"
                    data-pick
                    aria-label={`${lane.ordered ? `${at + 1}. ` : ""}${item.name}${item.text ? `, ${item.text}` : ""}, ${lane.label}`}
                    onPointerDown={down(id)}
                    onPointerMove={move}
                    onPointerUp={up}
                    onPointerCancel={cancel}
                    onClick={tap(id, lane.key)}
                    onKeyDown={keys(id, lane, at)}
                  >
                    {lane.ordered && <span className="tile-order">{at + 1}</span>}
                    <Tile item={item} width={size.width} phone={room.phone} />
                  </button>
                  {stepped(lane) && (
                    <span className="lane-steps">
                      <button type="button" aria-label={`Move ${item.name} earlier`} disabled={at === 0} onClick={() => onMove(id, lane.key, at - 1)}>
                        &lt;
                      </button>
                      <button type="button" aria-label={`Move ${item.name} later`} disabled={at === lane.ids.length - 1} onClick={() => onMove(id, lane.key, at + 1)}>
                        &gt;
                      </button>
                    </span>
                  )}
                </li>
              );
            })}
          </ol>
        </section>
      ))}
      {zoom.view}
    </div>
  );
}
