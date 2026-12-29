// The game page: the controller wired to the board, with the hand's gestures,
// the menu at a card, the cast strip, the keys and the slots others plug into.
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { Board as GameBoard, Card } from "../api/types";
import { Extras } from "../menu/Extras";
import { Toolbar } from "../menu/Menu";
import { uiOf, useUi } from "../menu/ui";
import { noticeCount } from "../menu/Menu";
import { AiBadge } from "../status/AiBadge";
import { controlNote } from "../status/control";
import { useConnection } from "../status/useConnection";
import { seenZones, withOtherZones } from "../status/zones";
import { arrowSpecs, pointedAt } from "../arrows/specs";
import { Board } from "../board/Board";
import { computeLayout, layoutForm, type Rect } from "../board/layout";
import { useBoardBox, type BoardBox } from "../board/useBoardBox";
import { Card as CardPicture } from "../cards/Card";
import type { CardView } from "../cards/types";
import type { Controller } from "../game/controller";
import { PassStatus } from "../passing/PassStatus";
import { PhaseMenu } from "../passing/PhaseMenu";
import { AlwaysAnswer } from "../passing/StackActions";
import { SettingsPage } from "../passing/SettingsPage";
import type { Settings } from "../passing/settings";
import { useHaptics, usePassing } from "../passing/usePassing";
import "../passing/passing.css";
import { CardMenu } from "./CardMenu";
import { CardPreview } from "./CardPreview";
import { findCard } from "./cards";
import { CastStrip, picking, stripNeeded } from "./CastStrip";
import { handTap } from "./gesture";
import { drafted, marksOf } from "./marks";
import { Sheets, type SheetName } from "./Sheets";
import { defaultSlots, type GameSlots } from "./slots";
import { useCardGestures } from "./useCardGestures";
import { useGame } from "./useGame";
import { useKeys, type Held } from "./useKeys";
import "./play.css";

export function GamePage({ gameId, slots = defaultSlots }: { gameId: string; slots?: GameSlots }) {
  const [held] = useState<Held>(() => ({ w: false, keep: false }));
  const game = useGame(gameId, { heldKeep: () => held.keep });
  return game ? <Table controller={game.controller} settings={game.settings} slots={slots} held={held} /> : <p>Opening...</p>;
}

const style = (r: Rect) => ({ left: r.x, top: r.y, width: r.w, height: r.h });

/** Where the strip and the questions go: the side rail when lying. Upright,
 * the turn and phase row and the hand are never covered: while the board is
 * picked from, over the opponent's rows and short of the stack; for the other
 * choices over our own rows. */
function dockStyle(box: BoardBox, onBoard: boolean, stacked: boolean) {
  const layout = emptyLayout(box);
  // with a stack, its head with the number keeps a place above the question
  if (layout.form.endsWith("landscape")) {
    const at = layout.slots.stack;
    const head = stacked ? 48 : 0;
    return { rail: true, style: style({ ...at, y: at.y + head, h: at.h - head }) };
  }
  const { zones, slots } = layout;
  const left = box.safe.left + 4;
  const right = box.safe.right + 4;
  if (onBoard) {
    const top = zones.oppLands!.y;
    const beside = stacked ? box.width - slots.stack.x + 4 : right;
    return { rail: false, style: { left, right: beside, top, maxHeight: zones.turn!.y - top } };
  }
  const bottom = zones.myLands!.y + zones.myLands!.h;
  return { rail: false, style: { left, right, bottom: box.height - bottom, maxHeight: bottom - zones.myCreatures!.y } };
}

/** The opponent's card backs; on a phone upright that row is a sliver, so the
 * top of their lands, short of the stack. */
function statusArea(box: BoardBox, stacked: boolean): Rect {
  const { form, zones, slots } = emptyLayout(box);
  if (form !== "phone-portrait") return zones.oppHand!;
  const lands = zones.oppLands!;
  return { x: lands.x, y: lands.y, w: stacked ? slots.stack.x - lands.x - 4 : lands.w, h: 0 };
}

/** The places of the zones, which no card moves. */
function emptyLayout(box: BoardBox) {
  const empty = { oppLands: [], oppCreatures: [], myCreatures: [], myLands: [] };
  return computeLayout({ ...box, rows: empty, hand: 0, oppHand: 0 });
}

function Table({ controller, settings, slots, held }: { controller: Controller; settings: Settings; slots: GameSlots; held: Held }) {
  const state = useSyncExternalStore(controller.subscribe, controller.getState);
  const passing = usePassing(controller, settings);
  useHaptics(controller, settings);
  const ui = useUi(controller);
  const connection = useConnection(state.connection);
  const [stepMenu, setStepMenu] = useState<string | null>(null);
  const page = useRef<HTMLDivElement>(null);
  const probe = useRef<HTMLDivElement>(null);
  const size = useBoardBox(page, probe);
  const [raised, setRaised] = useState<string | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [peek, setPeek] = useState({ zoom: false, faceDown: false });
  const [sheet, setSheet] = useState<SheetName | null>(null);
  const [zone, setZone] = useState<{ username: string; zone: string } | null>(null);
  const [folded, setFolded] = useState(false);
  /** The cast whose every step the player opened or closed. */
  const [stripOpen, setStripOpen] = useState<{ id: string; open: boolean } | null>(null);

  const play = (id: string) => {
    setRaised(null);
    void controller.tapCard(id, { direct: true });
  };
  const gestures = useCardGestures({ onHold: setPreview, onPlay: play });

  useKeys(controller, {
    held,
    peek: (what, on) => setPeek((now) => (now[what] === on ? now : { ...now, [what]: on })),
    escape: () => {
      if (uiOf(controller).close()) return;
      if (preview) setPreview(null);
      else if (stepMenu) setStepMenu(null);
      else if (sheet) setSheet(null);
      else if (raised) setRaised(null);
      else void controller.escape();
    },
    help: () => setSheet("keys"),
  });

  // a new question unfolds by itself
  const asking = controller.question()?.generation;
  const [seen, setSeen] = useState(asking);
  if (seen !== asking) {
    setSeen(asking);
    setFolded(false);
  }

  // a concede armed in the menu does not outlive it
  useEffect(() => {
    if (sheet !== "more") controller.disarmConcede();
  }, [controller, sheet]);

  const board: GameBoard | null = controller.board();
  if (!board) {
    // the box is measured from the first render on
    return (
      <div className="game-page" ref={page}>
        <div className="safe-probe" ref={probe} aria-hidden="true" />
        <p data-testid="connection">{state.connection}</p>
      </div>
    );
  }
  const props = { controller, board, state };
  const me = board.you ?? "";
  const hand = board.hands[me] ?? [];
  const main = controller.main()!;
  const marks = marksOf(board, state);
  const action = stripNeeded(state.action) ? state.action : null;
  const question = controller.question();
  const declaring = question?.player === me && (question.kind === "declare_attackers" || question.kind === "declare_blockers");
  const questions = action ? null : slots.questions(props);
  const asked = action ? null : controller.asked();
  const pickOnBoard = action ? picking(action) : declaring || asked?.controls.some((c) => c.type === "targets");
  const opened = !!action && stripOpen?.id === action.cardId && stripOpen.open;
  const dock = size && dockStyle(size, !!pickOnBoard && !opened, board.stack.length > 0);
  const undoable = controller.undoable();
  const canUndo = !!undoable && (undoable.permanents.length > 0 || undoable.cancel);

  const onCard = (id: string) => {
    const pointer = gestures.takePointer();
    if (hand.some((c) => c.id === id) && !state.action) {
      if (handTap(pointer, raised, id) === "raise") return setRaised(id);
      return play(id);
    }
    setRaised(null);
    if (held.w) return void controller.tapMana(id);
    void controller.tapCard(id, { direct: true });
  };

  const shown = preview ?? (peek.zoom ? gestures.hover?.id : null);
  const hovered = !shown && !state.menu && gestures.hover ? findCard(board, gestures.hover.id) : null;
  const large = shown ? findCard(board, shown) : null;
  const dragged = gestures.drag && findCard(board, gestures.drag.id);
  const wide = size && size.width >= size.height * 0.9 && Math.min(size.width, size.height) >= 500;
  const hidden = [...board.battlefield, ...board.exile].filter((c) => !c.face_up && c.card_name && c.owner === me);
  const stack = slots.stack(props);
  const phase = slots.phase({ ...props, menu: setStepMenu });

  return (
    <div className="game-page" ref={page} data-playmat={settings.account().playmat} {...gestures.bind}>
      <div className="safe-probe" ref={probe} aria-hidden="true" />
      <span hidden data-testid="game-id">
        {board.game_id}
      </span>
      <Board
        view={drafted(withOtherZones(board), state)}
        playable={state.playable}
        order={state.order}
        marks={marks}
        opened={[...Object.keys(marks).filter((id) => marks[id] === "chosen"), ...pointedAt(arrowSpecs(board, state))]}
        raised={raised && hand.some((c) => c.id === raised) ? raised : null}
        stops={controller.rules.stops()}
        face={settings.device().face}
        mainButton={{ label: main.label, meaning: main.meaning, disabled: main.disabled || state.busy > 0 }}
        onMain={() => void controller.pressMain()}
        onCard={onCard}
        onPlayer={(username) => void controller.tapTarget(username)}
        onZone={(username, name) => {
          // a zone with cards we have seen shows them
          if (seenZones(board)[username]?.includes(name as "hand")) uiOf(controller).set({ dialog: "seen", seen: { username, zone: name } });
          else setZone({ username, zone: name });
        }}
        onPhase={phase?.tap}
        onPhaseHold={phase?.hold}
        onPhaseMenu={phase?.menu}
        onPassUntil={() => setSheet("until")}
        onUndo={canUndo ? () => void (undoable.cancel ? controller.cancelCast() : controller.undo()) : undefined}
        keepPriority={controller.passing.keepPriority()}
        onKeepPriority={controller.passing.setKeepPriority}
        onMore={() => setSheet("more")}
        onMenu={() => setSheet("more")}
        onLog={() => uiOf(controller).set({ log: !ui.log })}
        notices={noticeCount(state)}
        onNotices={() => uiOf(controller).set({ dialog: "notices" })}
        turnNote={controlNote(board)}
        phaseNote={connection}
        oppBadge={controller.aiUid ? <AiBadge controller={controller} board={board} /> : null}
        seen={seenZones(board)}
        slots={{
          stack,
          preview: hovered && wide ? <CardPreview card={hovered} width={Math.min(300, size!.width * 0.18)} /> : null,
          buddy: slots.buddy(props),
          log: slots.log(props),
          menu: size && layoutForm(size.width, size.height) === "desk-landscape" ? <Toolbar controller={controller} state={state} more={() => setSheet("more")} /> : null,
        }}
      />
      {slots.arrows(props)}
      {passing && size && <PassStatus passing={passing} board={board} area={statusArea(size, board.stack.length > 0)} />}
      <Extras controller={controller} board={board} state={state} settings={settings} ui={ui} />
      {hovered && !wide && !gestures.drag && size && (
        <div className="hover-preview" style={gestures.hover!.x < size.width / 2 ? { right: 8 } : { left: 8 }}>
          <CardPreview card={hovered} width={Math.min(240, size.width * 0.3)} />
        </div>
      )}

      {dock && (
        <div className={`dock${dock.rail ? " dock-rail" : ""}`} style={dock.style}>
          {action && (
            <CastStrip
              key={action.cardId}
              controller={controller}
              board={board}
              state={state}
              compact={(!dock.rail || size!.height < 500) && picking(action)}
              open={opened}
              onOpen={(open) => setStripOpen({ id: action.cardId, open })}
            />
          )}
          {!action && (questions || declaring) && (
            <section className="question" data-testid="question">
              <button type="button" className="quiet" aria-expanded={!folded} onClick={() => setFolded(!folded)}>
                {folded ? "Show question" : "Show board"}
              </button>
              {!folded && (
                <>
                  {questions}
                  <AlwaysAnswer controller={controller} board={board} />
                  {asked?.controls.some((c) => c.type === "targets") && <Candidates controller={controller} board={board} />}
                  {declaring && question.kind === "declare_attackers" && (
                    <button type="button" data-testid="attack-all" onClick={controller.attackAll}>
                      All attack
                    </button>
                  )}
                  {declaring && <p>{question.kind === "declare_attackers" ? "Tap your attackers." : "Tap your blocker, then the attacker."}</p>}
                </>
              )}
            </section>
          )}
        </div>
      )}
      {slots.viewers({ ...props, open: zone, close: () => setZone(null) })}

      {state.menu && <CardMenu menu={state.menu} choose={(key) => void controller.choose(key)} close={controller.closeMenu} />}
      {sheet && sheet !== "settings" && <Sheets name={sheet} open={setSheet} controller={controller} menu={slots.menu({ ...props, settings, close: () => setSheet(null), logInList: !!size && layoutForm(size.width, size.height).startsWith("phone") })} />}
      {sheet === "settings" && <SettingsPage controller={controller} settings={settings} close={() => setSheet(null)} />}
      {stepMenu && passing && <PhaseMenu step={stepMenu} passing={passing} close={() => setStepMenu(null)} />}
      {large && (
        <>
          <div className="backdrop" onClick={() => setPreview(null)} />
          <div className="big-preview">
            <CardPreview card={large} width={Math.min(320, size!.width * 0.7, size!.height * 0.45)} />
            {preview && (
              <button type="button" onClick={() => setPreview(null)}>
                Close
              </button>
            )}
          </div>
        </>
      )}
      {peek.faceDown && (
        <div className="big-preview" data-testid="face-down">
          {hidden.length ? hidden.map((card) => <CardPreview key={card.id} card={card} width={180} />) : <p>No face-down cards of yours.</p>}
        </div>
      )}
      {dragged && <Ghost card={dragged} x={gestures.drag!.x} y={gestures.drag!.y} />}
      <Toasts notices={state.notices} top={size ? emptyLayout(size).zones.oppLands!.y : 4} />
    </div>
  );
}

/** The candidates of a target question that no tap on the board reaches. */
function Candidates({ controller, board }: { controller: Controller; board: GameBoard }) {
  const view = controller.asked();
  const control = view?.controls.find((c) => c.type === "targets");
  const affordance = control?.type === "targets" ? (control.affordance as { candidates?: Array<{ id: string; name: string }> } | null) : null;
  return (
    <p>
      {(affordance?.candidates ?? []).map((c) => (
        <button key={c.id} type="button" data-pick={c.id} onClick={() => void controller.tapTarget(c.id)}>
          {findCard(board, c.id)?.name ?? c.name}
        </button>
      ))}
    </p>
  );
}

/** The card that follows a drag. */
function Ghost({ card, x, y }: { card: Card; x: number; y: number }) {
  return (
    <span className="ghost" aria-hidden="true" style={{ left: x - 45, top: y - 63 }}>
      <CardPicture card={{ ...(card as unknown as CardView), id: `ghost-${card.id}` }} width={90} height={126} face="whole" />
    </span>
  );
}

/** What was refused or done, for a few seconds. */
function Toasts({ notices, top }: { notices: { id: number; text: string }[]; top: number }) {
  const [gone, setGone] = useState(0);
  const last = notices.at(-1)?.id ?? 0;
  useEffect(() => {
    const timer = setTimeout(() => setGone(last), 4000);
    return () => clearTimeout(timer);
  }, [last]);
  return (
    <ul className="toasts" data-testid="toast" style={{ top }}>
      {notices
        .filter((notice) => notice.id > gone)
        .slice(-3)
        .map((notice) => (
          <li key={notice.id}>{notice.text}</li>
        ))}
    </ul>
  );
}
