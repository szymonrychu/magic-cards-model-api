/** The main deck and sideboard as stacked cards in columns by mana value. A tap
 * or a drag moves one copy; holding a card, or a right click, shows it large. */
import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type PointerEvent as Press } from "react";
import { Card } from "../cards/Card";
import type { CardView } from "../cards/types";
import { cardFacts } from "../lobby/api";
import { stacks, total, type Entry, type Facts } from "../lobby/model";
import { BETWEEN, cardHeight, faceOf, fit, GAP, strip, tops, words, type Column } from "./layout";
import type { Boards, Zone } from "./model";

const HOLD_MS = 350;
const SLOP = 10;
const NAMES: Record<Zone, string> = { main: "Main deck", side: "Sideboard" };

type Drag = { name: string; from: Zone; x: number; y: number };

function useGestures(move: (name: string, from: Zone) => void, show: (name: string) => void) {
  const [drag, setDrag] = useState<Drag | null>(null);
  const press = useRef<{ x: number; y: number; held: boolean; dragged: boolean; touch: boolean } | null>(null);
  /** The click that ends a drag or a hold is not a tap. */
  const spent = useRef(false);

  useEffect(() => {
    // a card that was held is dragged, the page does not scroll with it
    const stop = (e: TouchEvent) => {
      if (press.current?.held) e.preventDefault();
    };
    document.addEventListener("touchmove", stop, { passive: false });
    return () => document.removeEventListener("touchmove", stop);
  }, []);

  const down = (e: Press, name: string, from: Zone) => {
    if (e.button !== 0) return;
    const state = { x: e.clientX, y: e.clientY, held: false, dragged: false, touch: e.pointerType !== "mouse" };
    press.current = state;
    spent.current = false;
    const timer = state.touch ? setTimeout(() => ((state.held = true), setDrag({ name, from, x: state.x, y: state.y })), HOLD_MS) : 0;
    const moved = (m: PointerEvent) => {
      const far = Math.hypot(m.clientX - state.x, m.clientY - state.y) > SLOP;
      if (state.touch && !state.held) {
        if (far) clearTimeout(timer);
        return;
      }
      if (far) state.dragged = true;
      if (state.dragged) setDrag({ name, from, x: m.clientX, y: m.clientY });
    };
    const end = (u: PointerEvent) => {
      clearTimeout(timer);
      removeEventListener("pointermove", moved);
      removeEventListener("pointerup", end);
      removeEventListener("pointercancel", end);
      press.current = null;
      setDrag(null);
      spent.current = state.held || state.dragged;
      if (u.type === "pointercancel") return;
      if (state.dragged) {
        const zone = document.elementFromPoint(u.clientX, u.clientY)?.closest<HTMLElement>("[data-zone]")?.dataset.zone;
        if (zone && zone !== from) move(name, from);
      } else if (state.held) show(name);
    };
    addEventListener("pointermove", moved);
    addEventListener("pointerup", end);
    addEventListener("pointercancel", end);
  };
  const tap = (name: string, from: Zone) => {
    if (!spent.current) move(name, from);
    spent.current = false;
  };
  return { drag, down, tap };
}

export function useFacts(boards: Boards) {
  const [facts, setFacts] = useState<Record<string, Facts | null>>({});
  const names = [...new Set([...boards.main, ...boards.side].map((e) => e.name))].sort().join("\n");
  useEffect(() => {
    let stale = false;
    const wanted = names ? names.split("\n") : [];
    void (async () => {
      for (let i = 0; i < wanted.length && !stale; i += 6) {
        const found = await Promise.all(wanted.slice(i, i + 6).map(async (n) => [n, await cardFacts(n)] as const));
        if (!stale) setFacts((now) => ({ ...now, ...Object.fromEntries(found) }));
      }
    })();
    return () => {
      stale = true;
    };
  }, [names]);
  return { facts, known: names.split("\n").every((n) => !n || n in facts) };
}

/** `tabs`: one board at a time (a phone upright). `split`: both side by side,
 * each scrolling by itself (a phone sideways). `fit`: both in sight, as large as
 * the box allows. `flow`: one under the other. */
export type Layout = "tabs" | "split" | "fit" | "flow";

function useBox() {
  const ref = useRef<HTMLDivElement>(null);
  const [box, setBox] = useState({ width: 0, height: 0 });
  useLayoutEffect(() => {
    const observer = new ResizeObserver(([entry]) => setBox({ width: entry.contentRect.width, height: entry.contentRect.height }));
    observer.observe(ref.current!);
    return () => observer.disconnect();
  }, []);
  return [ref, box] as const;
}

type Props = {
  boards: Boards;
  /** How many copies of a card the main deck has gained against the registered list. */
  changed: Map<string, number>;
  onMove: (name: string, from: Zone) => void;
  locked: boolean;
  layout: Layout;
  touch: boolean;
};

export function Boarding({ boards, changed, onMove, locked, layout, touch }: Props) {
  const [ref, box] = useBox();
  const { facts, known } = useFacts(boards);
  const [large, setLarge] = useState<string | null>(null);
  const [tab, setTab] = useState<Zone>("main");
  /** The lift of the finger that held a card must not close what it opened. */
  const pressed = useRef(false);
  const { drag, down, tap } = useGestures(locked ? () => undefined : onMove, (name) => {
    pressed.current = false;
    setLarge(name);
  });

  const columns: Record<Zone, Column[]> = { main: stacks(boards.main, facts).columns, side: stacks(boards.side, facts).columns };
  const sizing = { touch };
  const room = (across: number, space = box.width) => Math.floor((space - GAP * (across - 1)) / across);

  let width: number;
  let perRow: Record<Zone, number>;
  let beside = layout === "split";
  const fitted = layout === "fit" ? fit(columns.main, columns.side, box, sizing) : null;
  if (fitted) {
    ({ width, beside } = fitted);
    perRow = { main: fitted.main, side: fitted.side };
  } else if (layout === "split") {
    perRow = { main: Math.min(4, Math.max(1, columns.main.length)), side: 2 };
    width = Math.min(120, room(perRow.main + perRow.side, box.width - BETWEEN));
  } else {
    const across = box.width < 420 ? 4 : box.width < 620 ? 5 : Math.max(5, columns.main.length, columns.side.length);
    perRow = { main: across, side: across };
    width = Math.min(240, room(across));
  }
  width = Math.max(64, width);
  const face = faceOf(width);
  const height = cardHeight(width);

  const pile = (zone: Zone, cards: Entry[]) => {
    const at = tops(cards, width, sizing);
    return (
      <div className="lb-pile" style={{ width, height: height + at[cards.length - 1] }}>
        {cards.map((entry, i) => {
          const fact = facts[entry.name];
          const card: CardView = {
            id: entry.name,
            name: entry.name,
            zone,
            tapped: false,
            face_up: true,
            type_line: fact?.type_line,
            image: fact?.image,
          };
          const label = strip(entry.name, width, sizing);
          // the change of this pile: what one gains the other loses
          const delta = (changed.get(entry.name) ?? 0) * (zone === "main" ? 1 : -1);
          return (
            <div
              key={entry.name}
              className="mt-slot"
              style={{ top: at[i], width, height, "--w": `${width}px` } as CSSProperties}
              data-testid={`slot-${zone}-${entry.name}`}
              onPointerDown={(e) => down(e, entry.name, zone)}
              onContextMenu={(e) => {
                e.preventDefault();
                if (!drag) setLarge(entry.name);
              }}
            >
              <Card
                card={card}
                width={width}
                height={height}
                face={face}
                flags={{ count: entry.count }}
                tucked={i < cards.length - 1}
                onActivate={() => tap(entry.name, zone)}
              />
              <span className="mt-label" style={{ height: label.height - 3, fontSize: label.font }} aria-hidden="true">
                <span>
                  <b>{entry.count}x</b>
                  {delta ? <i className={delta > 0 ? "is-in" : "is-out"}>{delta > 0 ? `+${delta}` : delta}</i> : null}
                  {words(entry.name).map((part, n) =>
                    part.trim() ? (
                      <em key={n} className="mt-word">
                        {part}
                      </em>
                    ) : (
                      part
                    ),
                  )}
                </span>
              </span>
            </div>
          );
        })}
      </div>
    );
  };

  const zone = (name: Zone) => (
    <section className="mt-zone" data-zone={name} data-testid={`zone-${name}`} hidden={layout === "tabs" && tab !== name}>
      {layout !== "tabs" && (
        <h3>
          {NAMES[name]} ({total(boards[name])}
          {name === "side" ? " of 15" : ""})
        </h3>
      )}
      <div className="mt-columns" style={{ gap: GAP, width: perRow[name] * (width + GAP) - GAP }}>
        {columns[name].map((column) => (
          <div key={column.title} style={{ width }}>
            <p className="lb-mute lb-small">
              {column.title} ({total(column.cards)})
            </p>
            {pile(name, column.cards)}
          </div>
        ))}
        {!columns[name].length && <p className="lb-mute">Empty.</p>}
      </div>
    </section>
  );

  const other: Zone = drag?.from === "main" ? "side" : "main";
  const classes = `mt-boards mt-lay-${layout}${beside ? " mt-beside" : ""}`;
  return (
    <div ref={ref} className={classes}>
      {!known || !box.width ? (
        <p className="lb-mute">Loading the cards...</p>
      ) : (
        <>
          {layout === "tabs" && (
            <div className="mt-tabs" role="tablist">
              {(["main", "side"] as const).map((name) => (
                <button key={name} type="button" role="tab" aria-selected={tab === name} data-testid={`tab-${name}`} onClick={() => setTab(name)}>
                  {name === "main" ? "Main" : "Sideboard"} {total(boards[name])}
                </button>
              ))}
            </div>
          )}
          {zone("main")}
          {zone("side")}
        </>
      )}
      {drag && (
        <>
          <div className="mt-drop" data-zone={other}>
            Drop here: {NAMES[other].toLowerCase()}
          </div>
          <span className="mt-ghost" style={{ left: drag.x, top: drag.y }}>
            {drag.name}
          </span>
        </>
      )}
      {large && (
        <div className="lb-large" role="dialog" aria-modal="true" aria-label={large}
          onPointerDown={() => (pressed.current = true)}
          onClick={() => {
            if (pressed.current) setLarge(null);
            pressed.current = false;
          }}
        >
          {facts[large]?.image ? <img src={facts[large].image} alt={large} /> : <p className="lb-note">{large}</p>}
          <button type="button" autoFocus onKeyDown={(e) => e.key === "Escape" && setLarge(null)}>
            Close
          </button>
        </div>
      )}
    </div>
  );
}
