// The game page: the controller wired to the board, with the hand's gestures,
// the menu at a card, the cast strip, the keys and the slots others plug into.
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import type { Board as GameBoard, Card } from "../api/types";
import type { CardView, GameView } from "../cards/types";
import { aimOf, arrowSpecs, pointedAt } from "../arrows/specs";
import { Extras } from "../menu/Extras";
import { noticeCount, Toolbar } from "../menu/Menu";
import { uiOf, useUi } from "../menu/ui";
import { buddyFailure } from "../buddy/model";
import { AiBadge } from "../status/AiBadge";
import { controlNote } from "../status/control";
import { useConnection } from "../status/useConnection";
import { seenZones, withOtherZones } from "../status/zones";
import { Board } from "../board/Board";
import { computeLayout, layoutForm, type Rect } from "../board/layout";
import { knownInHand } from "../board/model";
import { useBoardBox, type BoardBox } from "../board/useBoardBox";
import { Card as CardPicture } from "../cards/Card";
import type { Controller } from "../game/controller";
import { PassStatus } from "../passing/PassStatus";
import { PhaseMenu } from "../passing/PhaseMenu";
import { SettingsPage } from "../passing/SettingsPage";
import type { Settings } from "../passing/settings";
import { useHaptics, usePassing } from "../passing/usePassing";
import "../passing/passing.css";
import { CardMenu } from "./CardMenu";
import { AskX } from "./AskX";
import { CardPreview } from "./CardPreview";
import { findCard } from "./cards";
import { CastStrip, picking, stripNeeded } from "./CastStrip";
import { NoGame } from "./NoGame";
import { takeDrags } from "./fling";
import { handTap } from "./gesture";
import { drafted, marksOf } from "./marks";
import { questionMarks } from "../questions/marks";
import { HeldPreview } from "../viewers/Zoom";
import type { ViewerRequest } from "../viewers/CardViewers";
import { control } from "../logic/control";
import { Sheets, type SheetName } from "./Sheets";
import { defaultSlots, type GameSlots } from "./slots";
import { useCardGestures } from "./useCardGestures";
import { useGame } from "./useGame";
import { useKeys, type Held } from "./useKeys";
import "./play.css";

export function GamePage({ gameId, slots = defaultSlots }: { gameId: string; slots?: GameSlots }) {
  const [held] = useState<Held>(() => ({ w: false, keep: false }));
  const game = useGame(gameId, { heldKeep: () => held.keep });
  return game ? <Table gameId={gameId} controller={game.controller} settings={game.settings} slots={slots} held={held} /> : <p>Opening...</p>;
}

/** What counts as a window open over the game: no key and no press acts on what
 * lies under one. On a phone the log is one; the buddy bubble never is. */
const WINDOWS = [
  ".viewer-layer, .zoom-layer, .big-preview, .card-menu, [data-testid=phase-menu], [data-settings]",
  // F8's panels and the AI status are sheets too
  ".sheet, .f8-panel, .since-left, .game-over",
  ".form-phone-portrait .log-panel, .form-phone-landscape .log-panel",
].join(", ");

const style = (r: Rect) => ({ left: r.x, top: r.y, width: r.w, height: r.h });

/** Where the cast strip goes: the side rail when lying. Upright it lies over
 * our own hand and may reach our lands row, so that the turn, both lands rows
 * and the numbers stay in sight; it gives way to whatever has to be picked. */
function dockStyle(box: BoardBox, known: number, pickable: (zone: Rect) => boolean, stacked: boolean, picks: boolean) {
  const layout = emptyLayout(box, known);
  // with a stack, its head with the number keeps a place above the strip
  const head = stacked ? 48 : 0;
  if (layout.form.endsWith("landscape")) {
    const at = layout.slots.stack;
    // a phone on its side is low: the strip takes the rail down to the main button
    const under = box.height < 500 ? layout.zones.main!.y - 4 : at.y + at.h;
    // a message shows above the buttons, and the strip gives it that room
    const message = { "--under-message": `${layout.slots.message.y - 4 - at.y - head}px` };
    return { rail: true, style: { ...style({ ...at, y: at.y + head, h: under - at.y - head }), ...message } };
  }
  const zones = layout.zones as Record<"oppCreatures" | "myCreatures" | "myLands" | "myHand", Rect>;
  const { oppCreatures, myCreatures, myLands, myHand } = zones;
  const bottom = myHand.y + myHand.h;
  // with nothing left to tap on the board it may grow over our creatures
  let top = !picks ? myCreatures.y : pickable(myLands) ? myHand.y : myLands.y;
  let end = bottom;
  if (pickable(myHand)) {
    const free = pickable(myCreatures) ? oppCreatures : myCreatures;
    [top, end] = [free.y, free.y + free.h];
  }
  // a phone's keep priority switch stays beside the strip
  const keep = layout.zones.keep;
  const right = keep && keep.y >= myHand.y - 2 ? box.width - keep.x + 4 : box.safe.right + 4;
  const side = { left: box.safe.left + 4, right };
  return { rail: false, style: { ...side, bottom: box.height - end, maxHeight: end - top } };
}

/** The places of the zones, which no card moves. */
function emptyLayout(box: BoardBox, known: number) {
  const empty = { oppLands: [], oppCreatures: [], myCreatures: [], myLands: [] };
  return computeLayout({ ...box, rows: empty, hand: 0, oppHand: 0, oppKnown: known });
}

function Table({ gameId, controller, settings, slots, held }: { gameId: string; controller: Controller; settings: Settings; slots: GameSlots; held: Held }) {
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
  const [viewing, setViewing] = useState<ViewerRequest | null>(null);
  /** The cast whose strip is folded away to show the board. */
  const [foldedCast, setFoldedCast] = useState<string | null>(null);
  /** The cast whose every step the player opened or closed. */
  const [stripOpen, setStripOpen] = useState<{ id: string; open: boolean } | null>(null);

  const play = (id: string) => {
    setRaised(null);
    void controller.tapCard(id, { direct: true });
  };
  const gestures = useCardGestures({ onHold: setPreview, onPlay: play });
  useEffect(takeDrags, []);
  useEffect(() => controller.windows(() => !!document.querySelector(WINDOWS)), [controller]);

  useKeys(controller, {
    held,
    peek: (what, on) => setPeek((now) => (now[what] === on ? now : { ...now, [what]: on })),
    // only the topmost thing closes
    escape: () => {
      const { menu, folded } = controller.getState();
      if (preview) setPreview(null);
      else if (menu) controller.closeMenu();
      else if (stepMenu) setStepMenu(null);
      else if (sheet) setSheet(null);
      else if (viewing) setViewing(null);
      else if (uiOf(controller).close()) return;
      else if (controller.asked() && !folded) controller.fold(true);
      else if (raised) setRaised(null);
      else void controller.escape();
    },
    help: () => setSheet("keys"),
  });

  // what was open over a running game closes when it ends
  const over = !!state.board && (!!state.board.winner || state.board.drawn);
  const [wasOver, setWasOver] = useState(over);
  if (over !== wasOver) {
    setWasOver(over);
    if (over) {
      setSheet(null);
      setStepMenu(null);
    }
  }
  useEffect(() => {
    if (over) controller.cancel();
  }, [controller, over]);

  // a concede armed in the menu does not outlive it
  useEffect(() => {
    if (sheet !== "more") controller.disarmConcede();
  }, [controller, sheet]);

  const board: GameBoard | null = controller.board();
  if (!board) {
    // the box is measured from the first render on
    return (
      <div className="game-page is-empty" ref={page}>
        <div className="safe-probe" ref={probe} aria-hidden="true" />
        <NoGame gameId={gameId} connection={state.connection} />
      </div>
    );
  }
  const props = { controller, board, state };
  const me = board.you ?? "";
  const hand = board.hands[me] ?? [];
  // the hand as drawn: cards playable from other zones lie in the same row
  const drawn = withOtherZones(board).hands[me] ?? [];
  const main = controller.main()!;
  const marks = marksOf(board, state);
  const asked = questionMarks(controller, state);
  const action = stripNeeded(state.action) ? state.action : null;
  const question = controller.question();
  const pregame = board.pregame;
  const answering =
    (!!question && control.decisionIsMine(board, question)) ||
    (!!pregame && ((pregame.step === "mulligan" && pregame.awaiting_mulligan.includes(me)) || pregame.opening_hand_actor === me));
  // a folded window comes back with the main button, before the game too
  const back = asked?.main ?? (pregame && answering && state.folded ? { label: "Answer the question", onMain: () => controller.fold(false) } : null);
  // what a window asks, only the window answers; Stop stays
  const above = (answering || !!action || !!state.ask) && main.run !== "stop" ? { label: "Answer above", disabled: true } : null;
  const opened = !!action && stripOpen?.id === action.cardId && stripOpen.open;
  // the zones that hold a card the next tap may choose
  const candidates = Object.keys(marks).filter((id) => marks[id] === "candidate");
  const holds: Partial<Record<keyof ReturnType<typeof emptyLayout>["zones"], boolean>> = {
    myHand: hand.some((c) => candidates.includes(c.id!)),
    myLands: board.battlefield.some((c) => c.controller === me && /\bLand\b/.test(c.type_line ?? "") && candidates.includes(c.id!)),
    myCreatures: board.battlefield.some((c) => c.controller === me && !/\bLand\b/.test(c.type_line ?? "") && candidates.includes(c.id!)),
  };
  const known = knownInHand(board as unknown as GameView).length;
  const zones = size && emptyLayout(size, known).zones;
  const dock = size && dockStyle(size, known, (zone) => Object.entries(holds).some(([name, held]) => held && zones![name as "myHand"]?.y === zone.y), board.stack.length > 0, !!action && picking(action));
  const folded = !!action && foldedCast === action.cardId;
  const undoable = controller.undoable();
  const canUndo = !!undoable && (undoable.permanents.length > 0 || undoable.cancel);

  const onCard = (id: string) => {
    const pointer = gestures.takePointer();
    // a card a question offers is picked by the first tap
    if (drawn.some((c) => c.id === id) && !state.action && !asked?.opened.includes(id)) {
      if (handTap(pointer, raised, id) === "raise") return setRaised(id);
      return play(id);
    }
    setRaised(null);
    if (held.w) return void controller.tapMana(id);
    void controller.tapCard(id, { direct: true });
  };

  // never over an open cast: a lying phone's strip would give it room
  const failure = over || action || state.ask || settings.muted() ? null : buddyFailure(state.log.entries, me);
  const buddyOff = failure && `Buddy is not running: ${failure}`;

  const shown = preview ?? (peek.zoom ? gestures.hover?.id : null);
  // nothing lies over the board while a target is aimed at
  const hovered = !shown && !state.menu && gestures.hover && !aimOf(board, state)?.follow ? findCard(board, gestures.hover.id) : null;
  const large = shown ? findCard(board, shown) : null;
  const shownToThem = new Set(board.hand_known_to_opponents?.[me]);
  const dragged = gestures.drag && findCard(board, gestures.drag.id);
  const wide = size && size.width >= size.height * 0.9 && Math.min(size.width, size.height) >= 500;
  const hidden = [...board.battlefield, ...board.exile].filter((c) => !c.face_up && c.card_name && c.owner === me);
  const form = size && layoutForm(size.width, size.height);
  const phone = !!form?.startsWith("phone");
  // a large lying screen has the toolbar: concede, report and lobby in reach
  const toolbar = form === "desk-landscape";
  // the board as drawn, with what is being declared: the large card says the same
  const shownBoard = (asked ? asked.view : drafted(board, state)) as GameBoard;
  const stack = slots.stack(props);
  const phase = slots.phase({ ...props, menu: setStepMenu });

  return (
    <div className="game-page" ref={page} data-playmat={settings.account().playmat} {...gestures.bind}>
      <div className="safe-probe" ref={probe} aria-hidden="true" />
      <span hidden data-testid="game-id">
        {board.game_id}
      </span>
      <Board
        view={withOtherZones(shownBoard) as unknown as GameView}
        playable={asked?.playable ?? state.playable}
        order={state.order}
        marks={marks}
        opened={[...(asked?.opened ?? []), ...Object.keys(marks).filter((id) => marks[id] === "chosen"), ...pointedAt(arrowSpecs(board, state))]}
        raised={raised && drawn.some((c) => c.id === raised) ? raised : null}
        stops={controller.rules.stops()}
        face={settings.device().face}
        mainButton={back ?? above ?? { label: main.label, meaning: main.meaning, disabled: main.disabled || (state.busy > 0 && main.run !== "stop") }}
        onMain={back?.onMain ?? (() => void controller.pressMain())}
        onCard={onCard}
        onPlayer={(username) => void controller.tapTarget(username)}
        onZone={(player, zone) => {
          // a zone with cards we have seen shows them
          if (seenZones(board)[player]?.includes(zone as "library")) uiOf(controller).set({ dialog: "seen", seen: { username: player, zone } });
          else if (zone === "graveyard" || zone === "exile") setViewing({ zone, player });
        }}
        onDecklist={() => setViewing({ zone: "decklist", player: me })}
        onSideboard={() => setViewing({ zone: "sideboard", player: me })}
        onPhase={phase?.tap}
        onPhaseHold={phase?.hold}
        onPhaseMenu={phase?.menu}
        onPassUntil={() => setSheet("until")}
        onUndo={canUndo ? () => void (undoable.cancel ? controller.cancelCast() : controller.undo()) : undefined}
        keepPriority={controller.passing.keepPriority()}
        // while a cast is open its strip has the switch for that cast
        onKeepPriority={action ? undefined : controller.passing.setKeepPriority}
        onMore={() => setSheet("more")}
        moreNew={noticeCount(state) > ui.noticesSeen}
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
          preview: hovered && wide ? <CardPreview card={hovered} board={shownBoard} seen={shownToThem.has(hovered.id!)} width={Math.min(300, size!.width * 0.18)} /> : null,
          buddy: slots.buddy(props),
          log: slots.log(props),
          menu: toolbar ? <Toolbar controller={controller} state={state} more={() => setSheet("more")} /> : null,
        }}
      />
      {slots.arrows(props)}
      {size && <PassStatus passing={passing} board={board} area={emptyLayout(size, known).slots.message} notices={state.notices} idle={buddyOff} />}
      <Extras controller={controller} board={board} state={state} settings={settings} ui={ui} />
      {hovered && !wide && !gestures.drag && size && (
        <div className="hover-preview" style={gestures.hover!.x < size.width / 2 ? { right: 8 } : { left: 8 }}>
          <CardPreview card={hovered} board={shownBoard} seen={shownToThem.has(hovered.id!)} width={Math.min(240, size.width * 0.3)} />
        </div>
      )}

      {dock && (action || state.ask) && (
        <div className={`dock${dock.rail ? " dock-rail" : ""}`} style={dock.style}>
          {action ? (
            <CastStrip
              key={action.cardId}
              controller={controller}
              board={board}
              state={state}
              compact={(!dock.rail || size!.height < 500) && picking(action)}
              open={opened}
              onOpen={(open) => setStripOpen({ id: action.cardId, open })}
              folded={folded}
              onFold={dock.rail ? undefined : (on) => setFoldedCast(on ? action.cardId : null)}
              onView={(player) => setViewing({ zone: "graveyard", player })}
            />
          ) : (
            <section className="strip">
              <AskX key={state.ask!.cardId} controller={controller} ask={state.ask!} />
            </section>
          )}
        </div>
      )}
      {/* a question comes first: a cast waits below it */}
      {slots.questions(props)}
      {slots.viewers({ ...props, open: viewing, close: () => setViewing(null) })}

      {state.menu && <CardMenu menu={state.menu} choose={(key) => void controller.choose(key)} close={controller.closeMenu} />}
      {sheet && sheet !== "settings" && (
        <Sheets
          name={sheet}
          open={setSheet}
          controller={controller}
          title={phone ? "More" : "Menu"}
          toolbar={toolbar}
          menu={slots.menu({
            ...props,
            settings,
            close: () => setSheet(null),
            logInList: phone,
            decks: size && !emptyLayout(size, known).zones.decklist ? (zone) => setViewing({ zone, player: me }) : undefined,
            report: !toolbar,
          })}
        />
      )}
      {sheet === "settings" && <SettingsPage controller={controller} settings={settings} close={() => setSheet(null)} />}
      {stepMenu && passing && <PhaseMenu step={stepMenu} passing={passing} close={() => setStepMenu(null)} />}
      {large && (
        <HeldPreview key={large.id} onClose={() => setPreview(null)}>
          <CardPreview card={large} board={shownBoard} seen={shownToThem.has(large.id!)} width={Math.min(320, size!.width * 0.7, size!.height * 0.45)} />
          {preview && <button type="button">Close</button>}
        </HeldPreview>
      )}
      {peek.faceDown && (
        <div className="big-preview" data-testid="face-down">
          {hidden.length ? hidden.map((card) => <CardPreview key={card.id} card={card} width={180} />) : <p>No face-down cards of yours.</p>}
        </div>
      )}
      {dragged && <Ghost card={dragged} x={gestures.drag!.x} y={gestures.drag!.y} />}
    </div>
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
