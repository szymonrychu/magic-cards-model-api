import { useEffect, useRef, type ReactNode } from "react";
import type { Board } from "../api/types";
import { Card as CardPicture } from "../cards/Card";
import type { CardView } from "../cards/types";
import { stepName } from "../board/PhaseStrip";
import type { Zone } from "../board/PlayerPanel";
import { plain, shortName, namedDefenders, type Line, type Part } from "../log/sentences";
import { replay } from "../logic/replay";
import { Markdown } from "../prose/Markdown";
import type { Moment, TurnMark } from "./moments";
import type { Message, Row, Step } from "./useReplay";

export function Timeline({ index, count, turnStarts, moments, seek, numbers = 10 }: { index: number; count: number; turnStarts: TurnMark[]; moments: Moment[]; seek(step: number): void; numbers?: number }) {
  const at = (step: number) => `${count > 1 ? (step / (count - 1)) * 100 : 0}%`;
  // enough room for each number, whatever the length of the game
  const every = Math.max(1, Math.ceil((turnStarts.at(-1)?.turn ?? 1) / numbers));
  // turn 0 is the pregame, a step or two wide
  const numbered = (i: number, turn: number) => turn > 0 && turn !== turnStarts[i - 1]?.turn && turn % every === 0;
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

/** A sentence, each card in it a button that shows the card. */
export function Words({ parts, onCard }: { parts: Part[]; onCard?(name: string): void }) {
  return parts.map((part, i) =>
    typeof part === "string" ? (
      part
    ) : onCard ? (
      <button
        key={i}
        type="button"
        className="card-link"
        onClick={(event) => {
          event.stopPropagation();
          onCard(part.card);
        }}
      >
        {shortName(part.card)}
      </button>
    ) : (
      shortName(part.card)
    ),
  );
}

interface Item {
  seqs: number[];
  first: number;
  last: number;
  actor: string | null;
  parts: Part[];
  reason: string;
  markdown: boolean;
  /** Quiet passes folded into this line; 0 for any other. */
  passes: number;
}

/** These kinds carry their own text; the others say the seat's reason. */
const OWN_TEXT = ["plan", "advice", "advice_approved", "reflection", "ai_review", "ai_review_failed", "report_problem", "script_run", "pregame_overruled"];

function itemsOf(messages: Message[], lines: Map<number, Line>, showAll: boolean): Item[] {
  const items: Item[] = [];
  for (const message of messages) {
    const line = lines.get(message.seq);
    if (!line) continue;
    const passes = !showAll && line.quiet ? 1 : 0;
    const reason = OWN_TEXT.includes(message.kind) ? message.text : line.reason;
    const before = items.at(-1);
    const same = before && (passes ? before.passes > 0 : !before.passes && before.reason === reason && plain(before.parts) === plain(line.parts));
    if (same) {
      before.seqs.push(message.seq);
      before.last = message.stepIndex;
      if (passes) before.passes++;
    } else {
      items.push({ seqs: [message.seq], first: message.stepIndex, last: message.stepIndex, actor: message.actor, parts: line.parts, reason, markdown: message.kind === "ai_review", passes });
    }
  }
  return items;
}

/** What has happened up to this step, the AI's reasoning with it. A tap goes to
 * the step, a tap on a card's name shows the card. */
export function EventList({ messages, lines, steps, index, moments, you, seek, showAll, onCard }: {
  messages: Record<string, unknown>[];
  lines: Map<number, Line>;
  steps: Step[];
  index: number;
  moments: Moment[];
  you: string;
  seek(step: number): void;
  showAll: boolean;
  onCard(name: string): void;
}) {
  const said = replay.messagesAt(messages, steps as unknown as Record<string, unknown>[], index) as unknown as Message[];
  const items = itemsOf(said, lines, showAll);
  const own = items.findIndex((item) => item.seqs.includes(steps[index]?.seq));
  const here = own >= 0 ? own : items.filter((item) => item.first <= index).length - 1;
  const current = useRef<HTMLLIElement>(null);
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // the list alone scrolls; scrollIntoView would move the page too
    if (!current.current || !list.current) return;
    const item = current.current.getBoundingClientRect();
    const box = list.current.getBoundingClientRect();
    list.current.scrollTop += item.top - box.top - Math.max(0, box.height - item.height) / 2;
  }, [index, here, items.length, showAll]);
  return (
    <div className="events" data-testid="events" ref={list}>
      {moments.length > 0 && (
        <section aria-label="Key moments">
          <h2>Key moments</h2>
          {moments.map((moment, i) => (
            <button key={i} type="button" className="event moment" data-testid="moment" onClick={() => seek(moment.step)}>
              <b>
                Turn {moment.turn}, {moment.player === you ? "you" : moment.player}: {moment.action}
              </b>
              <span>{moment.why}</span>
            </button>
          ))}
        </section>
      )}
      <ol aria-label="Events">
        {items.map((item, i) => (
          <li
            key={item.seqs[0]}
            ref={i === here ? current : undefined}
            className={`event${item.passes ? " passes" : ""} ${item.actor ? (item.actor === you ? "mine" : "theirs") : ""}`}
            aria-current={i === here ? "step" : undefined}
            onClick={() => seek(item.first)}
          >
            <button type="button" className="event-go" aria-label={`Go to step ${item.first + 1}`}>
              {item.first + 1}
            </button>
            <div>
              {item.passes ? (
                <b>
                  {item.passes} pass{item.passes > 1 ? "es" : ""}
                </b>
              ) : (
                <>
                  <b>
                    <Words parts={item.parts} onCard={onCard} />
                    {item.seqs.length > 1 ? ` x${item.seqs.length}` : ""}
                  </b>
                  {item.reason && (item.markdown ? <Markdown className="event-said" text={item.reason} /> : <span>{item.reason}</span>)}
                </>
              )}
            </div>
          </li>
        ))}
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
        {!!s.combat?.length && list("Combat", s.combat.map((line) => namedDefenders(line, s, row.active_player ?? "")))}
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
