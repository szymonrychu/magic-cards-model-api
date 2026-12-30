import { useState, type CSSProperties, type ReactNode } from "react";
import { createPortal } from "react-dom";
import type { Mark as Lit } from "../cards/describe";
import type { PlayerView } from "../cards/types";
import { Panel } from "../menu/Dialogs";
import type { Rect } from "./layout";
import { manaChips, type Limit } from "./mana";

export type Zone = "library" | "graveyard" | "exile" | "hand";

const ICONS: Record<Zone, string> = {
  library: "M6 3h12v15H6zM4 7v14h11",
  graveyard: "M6 21V9a6 6 0 0 1 12 0v12M3 21h18M12 8v7M9 11h6",
  exile: "M12 3a9 9 0 1 0 .01 0M7 17l10-10",
  hand: "M3 8l8-2 3 12-8 2zM13 6l8 2-3 12-4-1",
};
const COLOURS: Record<string, string> = { W: "#efe6c0", U: "#4f9bd9", B: "#8d8496", R: "#d4603f", G: "#5da955", C: "#b5bcc2" };
const LOCK = "M6 11h12v9H6zM8 11V8a4 4 0 0 1 8 0v3";
const CROSS = "M5 5l14 14M19 5L5 19";
const COUNTERS: Record<string, string> = { poison: "Ps", energy: "En" };

interface Mark {
  text: string;
  short: string;
}

export function playerMarks(player: PlayerView, dayNight?: string): Mark[] {
  const marks = player.marks ?? {};
  const out: Mark[] = [];
  const add = (text: string, short = text) => out.push({ text, short });
  for (const [kind, amount] of Object.entries(player.counters)) {
    if (amount) add(`${kind} ${amount}`, `${COUNTERS[kind] ?? kind.slice(0, 2)}${amount}`);
  }
  if (marks.monarch) add("Monarch", "Mon");
  if (marks.citys_blessing) add("City's blessing", "City");
  if (marks.speed) add(`Speed ${marks.speed}`, `Sp${marks.speed}`);
  if (marks.ring_temptations) add(`Ring ${marks.ring_temptations}`, `R${marks.ring_temptations}`);
  if (marks.dungeon) add(`${marks.dungeon.name}: ${marks.dungeon.room}`, "Dgn");
  if (marks.extra_turns) add(`Extra turns ${marks.extra_turns}`, `+${marks.extra_turns}T`);
  if (dayNight) add(dayNight === "day" ? "Day" : "Night");
  return out;
}

export interface PlayerPanelProps {
  player: PlayerView;
  side: "my" | "opp";
  area: Rect;
  font: number;
  /** Their cards in the shared exile zone. */
  exiled: number;
  /** A designation of the game, shown once, by the panel given it. */
  dayNight?: string;
  onZone?: (username: string, zone: Zone) => void;
  /** The life total is what is tapped to choose the player. */
  onPlayer?: (username: string) => void;
  mark?: Lit;
  badge?: ReactNode;
  /** Zones with cards the player has seen. */
  seen?: Zone[];
}

const place = (r: Rect): CSSProperties => ({ left: r.x, top: r.y, width: r.w, height: r.h });

export function PlayerPanel({ player, side, area, font, exiled, dayNight, onZone, onPlayer, mark: lit, badge, seen }: PlayerPanelProps) {
  const upright = area.h > area.w * 0.7;
  const marks = playerMarks(player, dayNight);
  const pool = manaChips(player.mana_pool);
  const [read, setRead] = useState<Limit | null>(null);
  const zones: [Zone, number][] = [
    ["library", player.library_count],
    ["graveyard", player.graveyard_count],
    ["hand", player.hand_count],
    ["exile", exiled],
  ];
  const crowded = marks.length + pool.length > 2;
  const columns = upright || area.w < 270 || (crowded && area.w < 420) ? 2 : 4;
  const lifeSize = upright ? Math.min(area.w * 0.42, area.h * (crowded ? 0.15 : 0.22)) : Math.min(area.h * 0.5, area.w * 0.14);
  const share = columns === 4 ? 0.62 : crowded ? 0.35 : 0.55;
  const gridWidth = upright ? area.w - 8 : Math.min(area.w * share, font * 22);
  const rows = 4 / columns;
  const cellWidth = Math.floor((gridWidth - (columns - 1) * 2) / columns);
  const cellHeight = Math.floor(
    Math.min(font * 2.8, upright ? Math.max(crowded ? 14 : 20, (area.h * (crowded ? 0.28 : 0.4)) / rows) : (area.h - 4) / rows - 2),
  );
  const words = upright ? area.w > 150 : area.w > 420;
  return (
    <div className={`panel panel-${side} ${upright ? "panel-column" : "panel-row"}`} style={place(area)}>
      {badge && <div className="panel-badge">{badge}</div>}
      <div className="panel-life">
        {onPlayer ? (
          <button
            type="button"
            data-testid={`${side}-life`}
            data-player={player.username}
            className={`life${lit ? ` is-${lit}` : ""}`}
            style={{ fontSize: Math.round(lifeSize) }}
            aria-label={`${player.username}: ${player.life} life`}
            onClick={() => onPlayer(player.username)}
          >
            {player.life}
          </button>
        ) : (
          <span role="img" data-testid={`${side}-life`} className="life" style={{ fontSize: Math.round(lifeSize) }} aria-label={`${player.username}: ${player.life} life`}>
            {player.life}
          </span>
        )}
        {upright && <span className="panel-name">{player.username}</span>}
      </div>
      <div className="piles" style={{ gridTemplateColumns: `repeat(${columns}, ${cellWidth}px)` }}>
        {zones.map(([zone, count]) => (
          <button
            key={zone}
            type="button"
            className={`pile${seen?.includes(zone) ? " has-seen" : ""}`}
            data-testid={`${side}-${zone === "hand" ? "hand-count" : zone}`}
            data-zone={zone}
            aria-label={`${player.username} ${zone}: ${count}${seen?.includes(zone) ? ", some seen" : ""}`}
            style={{ height: cellHeight, fontSize: Math.max(10, Math.min(cellHeight * 0.55, cellWidth * 0.3, font * 1.2)) }}
            onClick={() => onZone?.(player.username, zone)}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d={ICONS[zone]} />
            </svg>
            <span>{count}</span>
          </button>
        ))}
      </div>
      {(marks.length > 0 || pool.length > 0) && (
        <div className={`panel-marks${crowded ? " is-crowded" : ""}`}>
          {pool.map(({ colour, amount, limit }, i) => {
            if (!limit) {
              return (
                <span key={colour} className="mana" title={`${amount} ${colour} mana floating`} style={{ background: COLOURS[colour] }}>
                  {amount}
                </span>
              );
            }
            const label = `${amount} ${colour} mana, limited: ${limit.sentence}`;
            return (
              <button
                key={`${colour}-${i}`}
                type="button"
                className={`mana mana-limited${limit.understood ? "" : " is-unusable"}`}
                title={label}
                aria-label={label}
                style={{ backgroundColor: COLOURS[colour] }}
                onClick={() => setRead(limit)}
              >
                {amount}
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d={limit.understood ? LOCK : CROSS} />
                </svg>
              </button>
            );
          })}
          {marks.map((mark) => (
            <span key={mark.text} className="mark" title={mark.text} aria-label={mark.text}>
              {words ? mark.text : mark.short}
            </span>
          ))}
        </div>
      )}
      {read &&
        createPortal(
          <Panel title="Limited mana" testid="mana-limit" close={() => setRead(null)}>
            <p>
              {read.amounts.map(([colour, amount]) => `${amount} ${colour}`).join(", ")}: {read.sentence}
            </p>
          </Panel>,
          document.body,
        )}
    </div>
  );
}
