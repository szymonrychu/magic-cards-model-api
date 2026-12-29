import { useEffect, useRef, type ReactNode } from "react";
import type { Board } from "../api/types";
import { Card as CardPicture } from "../cards/Card";
import type { CardView } from "../cards/types";
import { stepName } from "../board/PhaseStrip";
import type { Zone } from "../board/PlayerPanel";
import { replay } from "../logic/replay";
import type { Moment, TurnMark } from "./moments";
import type { Message, Row } from "./useReplay";

export function Timeline({ index, count, turnStarts, moments, seek, numbers = 10 }: { index: number; count: number; turnStarts: TurnMark[]; moments: Moment[]; seek(step: number): void; numbers?: number }) {
  const at = (step: number) => `${count > 1 ? (step / (count - 1)) * 100 : 0}%`;
  // enough room for each number, whatever the length of the game
  const every = Math.max(1, Math.ceil(turnStarts.length / numbers));
  // turn 0 is the pregame, a step or two wide
  const numbered = (i: number, turn: number) => turn > 0 && i % every === 0;
  return (
    <div className="timeline" data-testid="timeline">
      <div className="timeline-marks">
        {turnStarts.map((mark, i) => (
          <span key={mark.step} className={`turn-mark${numbered(i, mark.turn) ? "" : " is-plain"}`} style={{ left: at(mark.step) }} data-turn={mark.turn}>
            {numbered(i, mark.turn) ? mark.turn : ""}
          </span>
        ))}
        {moments.map((moment, i) => (
          <button
            key={i}
            type="button"
            className="moment-mark"
            data-testid="moment-mark"
            style={{ left: at(moment.step) }}
            title={`Turn ${moment.turn}, ${moment.player}: ${moment.why}`}
            aria-label={`Key moment, turn ${moment.turn}, ${moment.player}`}
            onClick={() => seek(moment.step)}
          />
        ))}
      </div>
      <input
        type="range"
        data-testid="scrubber"
        aria-label="Step"
        min={0}
        max={Math.max(0, count - 1)}
        value={index}
        onChange={(e) => seek(Number(e.target.value))}
      />
    </div>
  );
}

/** What has been said up to this step, the AI's reasoning with it. A tap goes
 * to the step it was said at. */
export function EventList({ messages, steps, index, moments, you, seek }: {
  messages: Record<string, unknown>[];
  steps: Record<string, unknown>[];
  index: number;
  moments: Moment[];
  you: string;
  seek(step: number): void;
}) {
  const shown = replay.collapseMessages(replay.messagesAt(messages, steps, index)) as unknown as Message[];
  const current = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    // the list alone scrolls; scrollIntoView would move the page too
    const item = current.current;
    const list = item?.closest<HTMLElement>(".events");
    if (!item || !list) return;
    const top = item.offsetTop - list.offsetTop;
    if (top < list.scrollTop) list.scrollTop = top;
    else if (top + item.offsetHeight > list.scrollTop + list.clientHeight) list.scrollTop = top + Math.min(0, item.offsetHeight - list.clientHeight);
  }, [index, shown.length]);
  let found = false;
  return (
    <div className="events" data-testid="events">
      {moments.length > 0 && (
        <section aria-label="Key moments">
          <h2>Key moments</h2>
          {moments.map((moment, i) => (
            <button key={i} type="button" className="event moment" data-testid="moment" onClick={() => seek(moment.step)}>
              <b>
                Turn {moment.turn}, {moment.player}: {moment.action}
              </b>
              <span>{moment.why}</span>
            </button>
          ))}
        </section>
      )}
      <ol aria-label="Events">
        {shown.map((message) => {
          const here = index >= message.firstStepIndex && index <= message.lastStepIndex;
          const first = here && !found;
          found ||= here;
          return (
            <li key={`${message.seq}-${message.title}`}>
              <button
                type="button"
                ref={first ? current : undefined}
                className={`event ${message.actor ? (message.actor === you ? "mine" : "theirs") : ""}`}
                aria-current={here ? "step" : undefined}
                onClick={() => seek(message.firstStepIndex)}
              >
                <b>
                  {message.actor ? `${message.actor}: ` : ""}
                  {message.title}
                  {message.count > 1 ? ` x${message.count}` : ""}
                </b>
                {message.text && <span>{message.text}</span>}
              </button>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

/** A step no exact board was recorded for: what the ledger wrote down, in words. */
export function TextBoard({ row, you }: { row: Row; you: string }) {
  const s = row.snapshot ?? {};
  const players = Object.keys(s.life ?? s.hands ?? {}).sort((a, b) => Number(a === you) - Number(b === you));
  const owned = (lines: string[] | undefined, player: string) =>
    (lines ?? []).filter((line) => line.startsWith(`${player}: `)).map((line) => line.slice(player.length + 2));
  const list = (title: string, cards: string[]) => (
    <p>
      <b>
        {title} ({cards.length}):
      </b>{" "}
      {cards.join(", ") || "none"}
    </p>
  );
  return (
    <div className="text-board" data-testid="text-board">
      <p className="text-note">No exact board was recorded for this step. This is the written record; library counts are not in it.</p>
      <table data-testid="text-counts">
        <thead>
          <tr>
            {["", "Life", "Library", "Hand", "Graveyard", "Exile"].map((title) => (
              <th key={title}>{title}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {players.map((player) => (
            <tr key={player}>
              <th>{player}</th>
              <td>{s.life?.[player] ?? "?"}</td>
              <td>?</td>
              <td>{s.hands?.[player]?.length ?? "?"}</td>
              <td>{s.graveyards?.[player]?.length ?? "?"}</td>
              {player === players[0] && <td rowSpan={players.length}>{s.exile?.length ?? 0} in all</td>}
            </tr>
          ))}
        </tbody>
      </table>
      <p data-testid="text-turn">
        Turn {row.turn ?? "?"}, {row.step ? stepName(row.step) : "unknown step"}
        {row.active_player ? `, ${row.active_player === you ? "your" : "their"} turn` : ""}
      </p>
      <div className="text-lists">
        {players.map((player) => (
          <section key={player} aria-label={player}>
            <h2>{player}</h2>
            {list("Hand", s.hands?.[player] ?? [])}
            {list("Battlefield", owned(s.battlefield, player))}
            {list("Graveyard", s.graveyards?.[player] ?? [])}
          </section>
        ))}
        {list(
          "Stack",
          (s.stack ?? []).map((o) => `${o.name} (${o.controller})${o.targets?.length ? ` to ${o.targets.join(", ")}` : ""}`),
        )}
        {list("Exile, of both players", s.exile ?? [])}
        {/* an attacked planeswalker is written by its id */}
        {!!s.combat?.length && list("Combat", s.combat.map((line) => line.replace(/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}/g, "a permanent")))}
      </div>
    </div>
  );
}

export function ZoneCards({ board, username, zone }: { board: Board; username: string; zone: Zone }) {
  const cards =
    zone === "hand"
      ? (board.hands[username] ?? [])
      : zone === "graveyard"
        ? (board.graveyards[username] ?? [])
        : zone === "exile"
          ? board.exile.filter((c) => (c.owner ?? c.controller) === username)
          : [];
  const count = board.players.find((p) => p.username === username)?.library_count;
  return (
    <>
      <h2>
        {username}: {zone}
      </h2>
      {zone === "library" ? (
        <p>{count} cards. Nobody may look through a library.</p>
      ) : cards.length ? (
        <div className="zone-cards">
          {cards.map((card) => (
            <button key={card.id} type="button" className="zone-card" data-card-id={card.id}>
              <CardPicture card={{ ...(card as unknown as CardView), id: `viewer-${card.id}`, tapped: false }} width={90} height={126} face="whole" />
            </button>
          ))}
        </div>
      ) : (
        <p>No cards.</p>
      )}
    </>
  );
}

export function Sheet({ label, close, children }: { label: string; close(): void; children: ReactNode }) {
  return (
    <>
      <div className="backdrop" onClick={close} />
      <div className="replay-sheet" role="dialog" aria-label={label}>
        <button type="button" className="sheet-close" data-testid="sheet-close" onClick={close}>
          Close
        </button>
        {children}
      </div>
    </>
  );
}
