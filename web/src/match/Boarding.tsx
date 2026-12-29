/** The main deck and sideboard as stacked cards in columns by mana value. A tap
 * or a drag moves one copy; holding a card, or a right click, shows it large. */
import { useEffect, useRef, useState, type CSSProperties, type PointerEvent as Press } from "react";
import { Card } from "../cards/Card";
import type { CardView } from "../cards/types";
import { cardFacts } from "../lobby/api";
import { useWidth } from "../lobby/hooks";
import { stacks, total, type Entry, type Facts } from "../lobby/model";
import type { Boards, Zone } from "./model";

const HOLD_MS = 350;
const SLOP = 10;
const BESIDE_MIN = 78;
const BETWEEN = 24;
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

export function Boarding({ boards, onMove, locked }: { boards: Boards; onMove: (name: string, from: Zone) => void; locked: boolean }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const { facts, known } = useFacts(boards);
  const [large, setLarge] = useState<string | null>(null);
  /** The lift of the finger that held a card must not close what it opened. */
  const pressed = useRef(false);
  const { drag, down, tap } = useGestures(locked ? () => undefined : onMove, (name) => {
    pressed.current = false;
    setLarge(name);
  });

  const main = stacks(boards.main, facts).columns;
  const side = stacks(boards.side, facts).columns;
  const gap = 6;
  // the sideboard beside the main deck where both keep their names readable
  const both = main.length + side.length;
  const beside = width >= both * (BESIDE_MIN + gap) + BETWEEN;
  const across = width < 420 ? 4 : width < 620 ? 5 : Math.max(5, main.length, side.length);
  const room = beside ? (width - BETWEEN) / both - gap : (width - gap * (across - 1)) / across;
  const cardWidth = Math.max(64, Math.min(240, Math.floor(room)));
  const face = cardWidth < 130 ? "tile" : "whole";
  const cardHeight = Math.round(cardWidth * (face === "tile" ? 1.15 : 1.4));
    const big = cardWidth >= 180;
  // the height of a name strip: a long name on a narrow card takes a third line
  const perLine = (cardWidth - 10) / (big ? 8.6 : 6.6);
  const linesOf = (name: string) => (name.length + 5 > perLine * 1.8 ? 3 : 2);
  const step = (name: string) => Math.max(linesOf(name) * (big ? 18 : 14) + 4, Math.round(cardHeight * 0.14));

  const pile = (zone: Zone, cards: Entry[]) => {
    const tops = cards.reduce<number[]>((all, entry) => [...all, all[all.length - 1] + step(entry.name)], [0]);
    return (
    <div className="lb-pile" style={{ width: cardWidth, height: cardHeight + tops[cards.length - 1] }}>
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
        return (
          <div
            key={entry.name}
            className="mt-slot"
            style={{ top: tops[i], width: cardWidth, height: cardHeight, "--w": `${cardWidth}px` } as CSSProperties}
            data-testid={`slot-${zone}-${entry.name}`}
            onPointerDown={(e) => down(e, entry.name, zone)}
            onContextMenu={(e) => {
              e.preventDefault();
              if (!drag) setLarge(entry.name);
            }}
          >
            <Card
              card={card}
              width={cardWidth}
              height={cardHeight}
              face={face}
              flags={{ count: entry.count }}
              tucked={i < cards.length - 1}
              onActivate={() => tap(entry.name, zone)}
            />
            <span className={big ? "mt-label is-big" : "mt-label"} style={{ height: step(entry.name) - 3 }} aria-hidden="true">
              <span style={{ maxHeight: `${linesOf(entry.name) * 1.2}em` }}>
                <b>{entry.count}x</b>
                {entry.name}
              </span>
            </span>
          </div>
        );
      })}
    </div>
    );
  };

  const zone = (name: Zone, columns: typeof main) => (
    <section className="mt-zone" data-zone={name} data-testid={`zone-${name}`}>
      <h3>
        {NAMES[name]} ({total(boards[name])}
        {name === "side" ? " of 15" : ""})
      </h3>
      <div className="mt-columns" style={{ gap }}>
        {columns.map((column) => (
          <div key={column.title} style={{ width: cardWidth }}>
            <p className="lb-mute lb-small">
              {column.title} ({total(column.cards)})
            </p>
            {pile(name, column.cards)}
          </div>
        ))}
        {!columns.length && <p className="lb-mute">Empty.</p>}
      </div>
    </section>
  );

  const other: Zone = drag?.from === "main" ? "side" : "main";
  return (
    <div ref={ref} className={beside ? "mt-boards mt-beside" : "mt-boards"}>
      {!known || !width ? (
        <p className="lb-mute">Loading the cards...</p>
      ) : (
        <>
          {zone("main", main)}
          {zone("side", side)}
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
