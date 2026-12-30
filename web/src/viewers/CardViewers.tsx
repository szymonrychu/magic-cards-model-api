/** Graveyard and exile of both players, our sideboard and our decklist. The
 * page mounts it with the zone it was asked for, or null. */
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { Board, Card } from "../api/types";
import type { CardView } from "../cards/types";
import type { Controller } from "../game/controller";
import { costsOf, paying } from "../game/costs";
import { config, http } from "../logic/api";
import { CardGrid } from "./CardGrid";
import { fit } from "./fit";
import { useCardRoom } from "./useFit";
import { front, mainboard, pileName, type Item } from "./model";
import "./viewers.css";

export type ViewerZone = "graveyard" | "exile" | "sideboard" | "decklist";
export interface ViewerRequest {
  zone: ViewerZone;
  player: string;
}

export const asItem = (card: Card, id = card.id!): Item => ({
  id,
  name: card.face_up ? card.name : (card.card_name ?? "Face-down card"),
  card: { ...card, id } as unknown as CardView,
});

const TITLES: Record<ViewerZone, string> = { graveyard: "graveyard", exile: "exile", sideboard: "sideboard", decklist: "decklist" };

export function CardViewers({ controller, request, onClose }: { controller: Controller; request: ViewerRequest | null; onClose: () => void }) {
  useSyncExternalStore(controller.subscribe, controller.getState);
  const board = controller.board();
  const close = useRef<HTMLButtonElement>(null);
  const open = request !== null;
  useEffect(() => {
    if (open) close.current?.focus();
  }, [open]);
  if (!request || !board) return null;
  const { zone, player } = request;
  const mine = player === board.you;
  const graveyard = zone === "graveyard" ? (board.graveyards[player] ?? []).map((c) => asItem(c)).reverse() : [];
  // what can pay the cost being announced is picked here
  const action = controller.getState().action;
  const offers = new Set(action ? costsOf(action).flatMap((cost) => cost.candidates.map((c) => c.id)) : []);
  const payable = graveyard.filter((item) => offers.has(item.id));
  return (
    <div className="viewer-layer">
      <section
        className="viewer"
        role="dialog"
        aria-label={`${player} ${TITLES[zone]}`}
        data-testid="card-viewer"
        onKeyDown={(e) => {
          if (e.key !== "Escape") return;
          e.stopPropagation();
          onClose();
        }}
      >
        <header>
          <h2>{mine ? "Your" : `${player}'s`} {TITLES[zone]}</h2>
          <button ref={close} type="button" onClick={onClose}>
            Close
          </button>
        </header>
        {payable.length > 0 && (
          <div className="paying">
            <h3>Can pay the cost</h3>
            <CardGrid items={payable} picked={paying(action!)} onToggle={(id) => void controller.tapCard(id)} plain />
          </div>
        )}
        {zone === "graveyard" && <CardGrid items={graveyard.filter((item) => !offers.has(item.id))} />}
        {zone === "exile" && <CardGrid items={board.exile.filter((c) => (c.owner ?? c.controller) === player).map((c) => ({ ...asItem(c), note: pileName(c.exile_pile?.marker) }))} />}
        {(zone === "sideboard" || zone === "decklist") &&
          (mine ? <OwnDeck controller={controller} zone={zone} player={player} /> : <p>Hidden</p>)}
      </section>
    </div>
  );
}

function OwnDeck({ controller, zone, player }: { controller: Controller; zone: "sideboard" | "decklist"; player: string }) {
  const [read, setRead] = useState<Board | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let gone = false;
    controller
      .contents()
      .then((r) => !gone && setRead(r))
      .catch((e: Error) => !gone && setError(e.message));
    return () => {
      gone = true;
    };
  }, [controller, zone]);
  if (error) return <p role="alert">{error}</p>;
  if (!read) return <p>Loading...</p>;
  if (zone === "sideboard") {
    const items = (read.sideboard_contents?.[player] ?? []).map((entry, i) => ({
      ...asItem(entry.card as Card, `side${i}`),
      count: entry.count,
    }));
    return <CardGrid items={items} />;
  }
  return <Decklist board={read} player={player} />;
}

type Facts = Record<string, { card?: Card; value: number }>;

/** Cards of the deck the board does not show are looked up by name. */
function useFacts(board: Board, names: string[]): Facts | null {
  const [facts, setFacts] = useState<Facts | null>(null);
  const key = names.join("\n");
  useEffect(() => {
    let gone = false;
    const known: Facts = {};
    const you = board.you ?? "";
    const seen = [
      ...(board.library_contents?.[you] ?? []).map((e) => e.card as Card),
      ...(board.sideboard_contents?.[you] ?? []).map((e) => e.card as Card),
      ...board.battlefield,
      ...(board.hands[you] ?? []),
      ...(board.graveyards[you] ?? []),
      ...board.exile,
    ];
    for (const card of seen) {
      const name = front(card.card_name ?? card.name);
      if (card.mana_value != null) known[name] ??= { card, value: card.mana_value };
    }
    void Promise.all(
      key.split("\n").map(async (name) => {
        if (known[front(name)]) return;
        const found = await http
          .api<{ card?: { cmc?: number; type_line?: string }; images?: Record<string, string> }>(
            "GET",
            `${config.apiBase()}/cards/${encodeURIComponent(name)}`,
          )
          .catch(() => null);
        known[front(name)] = {
          value: found?.card?.cmc ?? 0,
          card: { id: name, name, zone: "library", tapped: false, face_up: true, type_line: found?.card?.type_line, image: found?.images?.normal, art_crop: found?.images?.art_crop },
        };
      }),
    ).then(() => !gone && setFacts(known));
    return () => {
      gone = true;
    };
  }, [board, key]);
  return facts;
}

function Decklist({ board, player }: { board: Board; player: string }) {
  const entries = mainboard(board.decklists?.[player] ?? "");
  const facts = useFacts(board, entries.map((e) => e.name));
  const room = useCardRoom();
  if (!entries.length) return <p>No decklist</p>;
  if (!facts) return <p>Loading...</p>;
  const left = new Map<string, number>();
  for (const e of board.library_contents?.[player] ?? []) {
    const name = front(e.card.card_name ?? e.card.name);
    left.set(name, (left.get(name) ?? 0) + e.count);
  }
  const columns = new Map<number, Item[]>();
  for (const { name, count } of entries) {
    const fact = facts[front(name)];
    const lands = /\bLand\b/.test(fact?.card?.type_line ?? "");
    const at = lands ? -1 : (fact?.value ?? 0);
    const item: Item = {
      ...(fact?.card ? asItem(fact.card, name) : { id: name, name }),
      name,
      count,
      note: `${left.get(front(name)) ?? 0} in library`,
    };
    columns.set(at, [...(columns.get(at) ?? []), item]);
  }
  const sorted = [...columns].sort((a, b) => a[0] - b[0]);
  const size = fit(
    sorted.map(([, items]) => ({ count: items.length, below: 18 })),
    room.boxes,
    { ...room, gap: 8, side: 8, between: 12, head: 24 },
  );
  return (
    <div className="columns">
      {sorted.map(([value, items], i) => (
          <section key={value} aria-label={value < 0 ? "Lands" : `Mana value ${value}`}>
            <h3>{value < 0 ? "Lands" : `Mana value ${value}`}</h3>
            <CardGrid items={items} plain size={{ width: size.width, columns: size.columns[i], cell: size.cells[i] }} />
          </section>
        ))}
    </div>
  );
}
