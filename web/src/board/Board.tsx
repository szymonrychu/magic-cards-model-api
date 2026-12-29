import { useRef, useState, type CSSProperties, type ReactNode } from "react";
import { pressGuard } from "../game/press";
import { Card, CardBack, KnownCard, type Face } from "../cards/Card";
import type { GameView } from "../cards/types";
import { computeLayout, layoutForm, pileThreshold, type Insets, type Layout, type Placed, type Rect, type RowName } from "./layout";
import { boardModel, slotOf, type Entry } from "./model";
import type { Mark } from "../cards/describe";
import { PhaseStrip, stepName, type Stops } from "./PhaseStrip";
import { PlayerPanel, type Zone } from "./PlayerPanel";
import { useBoardBox } from "./useBoardBox";
import "./board.css";

export interface BoardProps {
  view: GameView;
  /** Card id to the kinds of action it offers right now. */
  playable?: Record<string, string[]>;
  /** Cards that must not be piled, such as targets. */
  opened?: string[];
  face?: Face | "auto";
  /** Card ids in the order last seen, so that phasing moves nothing. */
  order?: string[];
  stops?: Stops;
  /** The main button always says what it does. A press counts only for the
   * `meaning` it began under. */
  mainButton: { label: string; disabled?: boolean; meaning?: string };
  /** Cards and players to light: what may be chosen, what is, what will pay. */
  marks?: Record<string, Mark>;
  /** A hand card lifted out of the hand. */
  raised?: string | null;
  /** Shown while there is something to take back. */
  onUndo?: () => void;
  keepPriority?: boolean;
  onKeepPriority?: (on: boolean) => void;
  onPlayer?: (username: string) => void;
  slots?: { stack?: ReactNode; preview?: ReactNode; log?: ReactNode; buddy?: ReactNode; menu?: ReactNode };
  onCard?: (id: string) => void;
  onZone?: (username: string, zone: Zone) => void;
  onPhase?: (step: string) => void;
  onPhaseHold?: (step: string) => void;
  onPhaseMenu?: (step: string) => void;
  onMain?: () => void;
  onPassUntil?: () => void;
  onMore?: () => void;
  onMenu?: () => void;
  onLog?: () => void;
  /** Direct buttons on a large screen; a phone has them in More. */
  onDecklist?: () => void;
  onSideboard?: () => void;
  /** How many engine notices there are, and where a tap goes. */
  notices?: number;
  onNotices?: () => void;
  /** Something in More has not been seen. */
  moreNew?: boolean;
  /** What the turn or the phase label says instead of its usual words. */
  turnNote?: { long: string; short: string };
  phaseNote?: string;
  /** At the opponent's name or numbers. */
  oppBadge?: ReactNode;
  /** Zones with cards the player has seen, by username. */
  seen?: Record<string, Zone[]>;
  /** Read only use: when given (null too) none of the game's buttons is drawn,
   * and this lies where they were. */
  controls?: ReactNode;
  /** Their hand face up where the layout has room, for a finished game. */
  openHand?: boolean;
}

const place = (r: Rect): CSSProperties => ({ left: r.x, top: r.y, width: r.w, height: r.h });
const NO_STOPS: Stops = { mine: [], theirs: [] };

/** The board fills its parent and lays itself out from that box alone. */
export function Board(props: BoardProps) {
  const ref = useRef<HTMLDivElement>(null);
  const probe = useRef<HTMLDivElement>(null);
  const box = useBoardBox(ref, probe);
  return (
    <div className="board" ref={ref}>
      <div className="safe-probe" ref={probe} aria-hidden="true" />
      {box && box.width > 0 && box.height > 0 && <Table {...props} {...box} />}
    </div>
  );
}

function Table(props: BoardProps & { width: number; height: number; safe: Insets }) {
  const { view, width, height, safe } = props;
  const model = boardModel(view, {
    playable: props.playable,
    opened: props.opened,
    order: props.order,
    marks: props.marks,
    threshold: pileThreshold(layoutForm(width, height)),
  });
  const layout = computeLayout({
    width,
    height,
    safe,
    face: props.face,
    openHand: props.openHand,
    hand: model.hand.length,
    oppHand: model.oppHand,
    oppKnown: model.oppKnown.length,
    rows: {
      oppLands: model.rows.oppLands.map(slotOf),
      oppCreatures: model.rows.oppCreatures.map(slotOf),
      myCreatures: model.rows.myCreatures.map(slotOf),
      myLands: model.rows.myLands.map(slotOf),
    },
  });
  const { zones, font } = layout;
  const stops = props.stops ?? NO_STOPS;
  const mine = view.active_player === model.me.username;
  const step = view.first_strike_damage_step ? "combat_damage" : view.step;
  const exiled = (name: string) => view.exile.filter((c) => (c.owner ?? c.controller) === name).length;
  const phone = layout.form.startsWith("phone");
  const [guard] = useState(pressGuard);
  const meaning = props.mainButton.meaning ?? props.mainButton.label;
  const readOnly = props.controls !== undefined;
  const raisedHand = model.hand.some((entry) => entry.card.id === props.raised);
  return (
    <div className={`table form-${layout.form}`} data-form={layout.form} style={{ fontSize: font }}>
      {(["opp", "my"] as const).map((side) => {
        const area = zones[`${side}Panel`]!;
        const player = side === "my" ? model.me : model.opp;
        return (
          <PlayerPanel
            key={side}
            side={side}
            player={player}
            area={area}
            font={font}
            exiled={exiled(player.username)}
            dayNight={side === "my" ? view.marks?.day_night : undefined}
            onZone={props.onZone}
            badge={side === "opp" ? props.oppBadge : null}
            seen={props.seen?.[player.username]}
            onPlayer={props.onPlayer}
            mark={props.marks?.[player.username]}
          />
        );
      })}

      <div className="zone zone-opp" role="group" data-testid="opp-hand" aria-label={`${model.opp.username} hand, ${model.oppHand} cards`} style={place(zones.oppHand!)}>
        {layout.oppOpen
          ? (view.hands[model.opp.username] ?? []).map((card, i) => {
              const r = layout.oppHand[i];
              const next = layout.oppHand[i + 1];
              return r ? (
                <Card
                  key={card.id}
                  card={card}
                  face={layout.face}
                  width={r.w}
                  height={r.h}
                  style={{ left: r.x, top: r.y }}
                  visible={next && next.x < r.x + r.w - 2 ? next.x - r.x : undefined}
                  onActivate={props.onCard}
                />
              ) : null;
            })
          : layout.oppHand.map((r, i) => {
              const card = i < layout.oppKnown ? model.oppKnown[i] : null;
              return card ? (
                <KnownCard key={card.id} card={card} flags={{ mark: props.marks?.[card.id] }} width={r.w} height={r.h} style={{ left: r.x, top: r.y }} onActivate={props.onCard} />
              ) : (
                <CardBack key={i} width={r.w} height={r.h} style={{ left: r.x, top: r.y }} />
              );
            })}
      </div>

      <Row name="oppLands" testid="opp-lands" label="Their lands" layout={layout} entries={model.rows.oppLands} onCard={props.onCard} />
      <Row name="oppCreatures" testid="opp-creatures" label="Their creatures and permanents" layout={layout} entries={model.rows.oppCreatures} onCard={props.onCard} />
      <Row name="myCreatures" testid="my-creatures" label="Your creatures and permanents" layout={layout} entries={model.rows.myCreatures} onCard={props.onCard} />
      <Row name="myLands" testid="my-lands" label="Your lands" layout={layout} entries={model.rows.myLands} onCard={props.onCard} />

      {props.turnNote ? (
        <div className={`label turn noted ${mine ? "mine" : "theirs"}`} data-testid="turn" title={props.turnNote.long} style={{ ...place(zones.turn!), fontSize: Math.max(10, Math.min(font, zones.turn!.h * 0.4, 14)) }}>
          {phone ? props.turnNote.short : props.turnNote.long}
        </div>
      ) : (
        <div className={`label turn ${mine ? "mine" : "theirs"}`} data-testid="turn" style={labelStyle(zones.turn!, font, "Their turn")}>
          {zones.turn!.w < font * 7 ? (mine ? "Yours" : "Theirs") : mine ? "Your turn" : "Their turn"}
        </div>
      )}
      <div className="label" data-testid="phase" style={labelStyle(zones.phase!, font, props.phaseNote ?? stepName(step))}>
        {props.phaseNote ? <span data-testid="connection" role="status">{props.phaseNote}</span> : stepName(step)}
      </div>
      <PhaseStrip area={zones.strip!} columns={layout.stripColumns} step={step} stops={stops} onPhase={props.onPhase} onHold={props.onPhaseHold} onMenu={props.onPhaseMenu} />

      <div
        className={`zone zone-my hand${layout.form === "phone-landscape" ? " hand-half" : ""}${raisedHand ? " has-raised" : ""}`}
        role="group"
        data-testid="my-hand"
        aria-label={`Your hand, ${model.hand.length} cards`}
        style={place(zones.myHand!)}
      >
        {model.hand.map((entry, i) => {
          const r = layout.hand[i];
          const raised = entry.card.id === props.raised;
          // a raised card is whole, whatever the half hand hides
          const top = raised ? Math.min(r.y, zones.myHand!.h - r.h) - Math.round(r.h * 0.28) : r.y;
          return (
            <Card
              key={entry.card.id}
              card={entry.card}
              flags={entry.flags}
              face={layout.face}
              width={r.w}
              height={r.h}
              style={{ left: r.x, top, zIndex: raised ? 100 : i }}
              visible={!raised && layout.hand[i + 1] && layout.hand[i + 1].x < r.x + r.w - 2 ? layout.hand[i + 1].x - r.x : undefined}
              onActivate={props.onCard}
            />
          );
        })}
      </div>

      {!readOnly && (
        <>
          <button
            type="button"
            className="button main-button"
            data-testid="main-button"
            disabled={props.mainButton.disabled}
            style={{ ...place(zones.main!), fontSize: fitText(props.mainButton.label, zones.main!, font * 1.5) }}
            onPointerDown={() => guard.press(meaning)}
            onPointerCancel={guard.drop}
            onKeyDown={guard.drop}
            onClick={() => guard.accept(meaning) && props.onMain?.()}
          >
            {props.mainButton.label}
          </button>
          {props.onUndo && <SideButton area={zones.undo} font={font} testid="undo" text="Undo" onClick={props.onUndo} />}
          {props.onKeepPriority && zones.keep && (
            <button
              type="button"
              className={`button side-button keep${props.keepPriority ? " is-on" : ""}`}
              data-testid="keep-priority"
              aria-pressed={props.keepPriority}
              // three lines: the words and the state, "priority" the widest
              style={{ ...place(zones.keep), fontSize: Math.max(9, Math.min(font, 18, Math.floor((zones.keep.w - 6) / 5), Math.floor(zones.keep.h / 3.6))) }}
              onClick={() => props.onKeepPriority!(!props.keepPriority)}
            >
              <span>Keep</span> <span>priority</span> <b>{props.keepPriority ? "ON" : "OFF"}</b>
            </button>
          )}
          <SideButton area={zones.passUntil} font={font} testid="pass-until" text="Pass until" onClick={props.onPassUntil} />
          <SideButton area={zones.more} font={font} testid="more" text="More" fresh={props.moreNew} onClick={props.onMore} />
          {props.onDecklist && <SideButton area={zones.decklist} font={font} testid="decklist" text="Deck" onClick={props.onDecklist} />}
          {props.onSideboard && <SideButton area={zones.sideboard} font={font} testid="sideboard" text="Side" onClick={props.onSideboard} />}
          <SideButton area={zones.logButton} font={font} testid="log-button" text="Log" onClick={props.onLog} />
          {!!props.notices && <SideButton area={zones.notices} font={font} testid="notices-chip" text={`Notices (${props.notices})`} onClick={props.onNotices} />}
          {zones.menu && props.slots?.menu ? (
            <div className="slot" data-slot="menu" style={place(zones.menu)}>
              {props.slots.menu}
            </div>
          ) : (
            <SideButton area={phone ? null : zones.menu} font={font} testid="menu" text="Menu" onClick={props.onMenu} />
          )}
        </>
      )}

      <Slot name="preview" area={layout.slots.preview} content={props.slots?.stack ? null : props.slots?.preview} />
      <Slot name="stack" area={layout.slots.stack} content={props.slots?.stack} />
      <Slot name="buddy" area={layout.slots.buddy} content={props.slots?.buddy} />
      <Slot name="log" area={layout.slots.log} content={props.slots?.log} />
      <Slot name="controls" area={around([zones.main, zones.passUntil, zones.more, zones.undo, zones.keep])} content={props.controls} />
    </div>
  );
}

/** The box around the buttons' places. */
function around(areas: (Rect | null | undefined)[]): Rect {
  const found = areas.filter((r) => !!r);
  const x = Math.min(...found.map((r) => r.x));
  const y = Math.min(...found.map((r) => r.y));
  return { x, y, w: Math.max(...found.map((r) => r.x + r.w)) - x, h: Math.max(...found.map((r) => r.y + r.h)) - y };
}

/** The largest size at which the words, wrapped, fit the button. */
function fitText(text: string, area: Rect, max: number): number {
  const longest = Math.max(...text.split(" ").map((word) => word.length));
  // a wide font and the border included
  let size = Math.floor(Math.min(max, (area.w - 12) / (longest * 0.88)));
  while (size > 8 && Math.ceil((text.length * size * 0.6) / (area.w - 8)) * size * 1.15 > area.h - 4) size--;
  return Math.max(8, size);
}

function labelStyle(area: Rect, font: number, text: string): CSSProperties {
  return { ...place(area), fontSize: Math.max(10, Math.min(font * 1.2, area.h * 0.7, (area.w - 6) / (text.length * 0.6))) };
}

function SideButton({ area, font, testid, text, fresh, onClick }: { area: Rect | null; font: number; testid: string; text: string; fresh?: boolean; onClick?: () => void }) {
  return area ? (
    <button
      type="button"
      className={`button side-button${fresh ? " is-new" : ""}`}
      data-testid={testid}
      style={{ ...place(area), fontSize: fitText(text, area, Math.min(font, 24)) }}
      onClick={onClick}
    >
      {text}
    </button>
  ) : null;
}

function Slot({ name, area, content }: { name: string; area: Rect | null; content: ReactNode }) {
  return area && content ? (
    <div className="slot" data-slot={name} style={place(area)}>
      {content}
    </div>
  ) : null;
}

interface RowProps {
  name: RowName;
  testid: string;
  label: string;
  layout: Layout;
  entries: Entry[];
  onCard?: (id: string) => void;
}

function Row({ name, testid, label, layout, entries, onCard }: RowProps) {
  const zone = layout.zones[name]!;
  const toMiddle = name.startsWith("opp") ? layout.lift : -layout.lift;
  return (
    <div className={`zone zone-${name.startsWith("opp") ? "opp" : "my"}`} role="group" aria-label={label} data-testid={testid} data-squeezed={layout.squeezed[name] || undefined} style={place(zone)}>
      {entries.map((entry, i) => (
        <Stacked
          key={entry.card.id}
          entry={entry}
          at={layout.rows[name][i]}
          face={layout.face}
          lift={entry.flags.attacking || entry.flags.blocking ? toMiddle : 0}
          onCard={onCard}
        />
      ))}
    </div>
  );
}

/** A card with what is tucked behind it, or a pile. */
function Stacked({ entry, at, face, lift, onCard }: { entry: Entry; at: Placed; face: Face; lift: number; onCard?: (id: string) => void }) {
  const turned = entry.card.tapped ? " is-tapped" : "";
  return (
    <div
      className="stacked"
      style={{ left: at.x, top: at.y, width: at.w, height: at.h, zIndex: at.z, transform: lift ? `translateY(${lift}px)` : undefined }}
    >
      {[...at.backs].reverse().map((p, i) => (
        <span key={i} className={`pile-back${turned}`} aria-hidden="true" style={{ left: p.x, top: p.y, width: at.cardW, height: at.cardH }} />
      ))}
      {entry.under
        .map((under, i) => ({ ...under, p: at.under[i] }))
        .reverse()
        .map(({ card, flags, p }) => (
          <Card
            key={card.id}
            card={card}
            flags={flags}
            face={face}
            width={at.cardW}
            height={at.cardH}
            style={{ left: p.x, top: p.y }}
            onActivate={onCard}
            hidden={at.hidden}
            tucked
          />
        ))}
      <Card
        card={entry.card}
        flags={entry.flags}
        face={face}
        width={at.cardW}
        height={at.cardH}
        style={{ left: at.host.x, top: at.host.y }}
        onActivate={onCard}
        visible={at.visible}
        hidden={at.hidden}
      />
      {entry.ids.length > 1 && (
        <span
          className="card-count"
          aria-hidden="true"
          // at the card's bottom left, which a tapped card turns to the top left
          style={{
            fontSize: Math.max(10, Math.round(at.cardW * 0.14)),
            left: at.hidden,
            ...(entry.card.tapped && { bottom: "auto", top: 0 }),
          }}
        >
          x{entry.ids.length}
        </span>
      )}
    </div>
  );
}
