// The game page: the controller wired to the board, with the hand's gestures,
// the menu at a card, the cast strip, the keys and the slots others plug into.
import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import type { Board as GameBoard, Card } from "../api/types";
import type { CardView, GameView } from "../cards/types";
import { aimOf, arrowSpecs, pointedAt } from "../arrows/specs";
import { Board } from "../board/Board";
import { computeLayout, type Rect } from "../board/layout";
import { useBoardBox, type BoardBox } from "../board/useBoardBox";
import { Card as CardPicture } from "../cards/Card";
import type { Controller } from "../game/controller";
import { CardMenu } from "./CardMenu";
import { AskX } from "./AskX";
import { CardPreview } from "./CardPreview";
import { findCard } from "./cards";
import { CastStrip, picking, stripNeeded } from "./CastStrip";
import { handTap } from "./gesture";
import { drafted, marksOf } from "./marks";
import { questionMarks } from "../questions/marks";
import { place } from "../questions/place";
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
  const controller = useGame(gameId, { heldKeep: () => held.keep });
  return controller ? <Table controller={controller} slots={slots} held={held} /> : <p>Opening...</p>;
}

const style = (r: Rect) => ({ left: r.x, top: r.y, width: r.w, height: r.h });

/** Where the cast strip goes: the side rail when lying. Upright it lies over
 * our own hand and may reach our lands row, so that the turn, both lands rows
 * and the numbers stay in sight; it gives way to whatever has to be picked. */
function dockStyle(box: BoardBox, pickable: (zone: Rect) => boolean, stacked: boolean, picks: boolean) {
  const layout = emptyLayout(box);
  // with a stack, its head with the number keeps a place above the strip
  const head = stacked ? 48 : 0;
  if (layout.form.endsWith("landscape")) {
    const at = layout.slots.stack;
    // a phone on its side is low: the strip takes the rail down to the main button
    const under = box.height < 500 ? layout.zones.main!.y - 4 : at.y + at.h;
    return { rail: true, style: style({ ...at, y: at.y + head, h: under - at.y - head }) };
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
function emptyLayout(box: BoardBox) {
  const empty = { oppLands: [], oppCreatures: [], myCreatures: [], myLands: [] };
  return computeLayout({ ...box, rows: empty, hand: 0, oppHand: 0 });
}

function Table({ controller, slots, held }: { controller: Controller; slots: GameSlots; held: Held }) {
  const state = useSyncExternalStore(controller.subscribe, controller.getState);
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

  const closeSheet = (next: SheetName | null) => {
    if (!next) controller.disarm();
    setSheet(next);
  };
  const play = (id: string) => {
    setRaised(null);
    void controller.tapCard(id, { direct: true });
  };
  const gestures = useCardGestures({ onHold: setPreview, onPlay: play });

  useKeys(controller, {
    held,
    peek: (what, on) => setPeek((now) => (now[what] === on ? now : { ...now, [what]: on })),
    covered: () => !!(controller.getState().menu || sheet || viewing || preview),
    // only the topmost thing closes
    escape: () => {
      const { menu, folded } = controller.getState();
      if (preview) setPreview(null);
      else if (menu) controller.closeMenu();
      else if (sheet) closeSheet(null);
      else if (viewing) setViewing(null);
      else if (controller.asked() && !folded) controller.fold(true);
      else if (raised) setRaised(null);
      else void controller.escape();
    },
    help: () => setSheet("keys"),
  });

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
  const asked = questionMarks(controller, state);
  const action = stripNeeded(state.action) ? state.action : null;
  const question = controller.question();
  const pregame = board.pregame;
  const answering = pregame
    ? pregame.awaiting_mulligan.includes(me) || pregame.opening_hand_actor === me
    : !!question && control.decisionIsMine(board, question);
  // a folded window comes back with the main button, before the game too
  const back = asked?.main ?? (pregame && answering && state.folded ? { label: "Answer the question", onMain: () => controller.fold(false) } : null);
  const opened = !!action && stripOpen?.id === action.cardId && stripOpen.open;
  // the zones that hold a card the next tap may choose
  const candidates = Object.keys(marks).filter((id) => marks[id] === "candidate");
  const holds: Partial<Record<keyof ReturnType<typeof emptyLayout>["zones"], boolean>> = {
    myHand: hand.some((c) => candidates.includes(c.id!)),
    myLands: board.battlefield.some((c) => c.controller === me && /\bLand\b/.test(c.type_line ?? "") && candidates.includes(c.id!)),
    myCreatures: board.battlefield.some((c) => c.controller === me && !/\bLand\b/.test(c.type_line ?? "") && candidates.includes(c.id!)),
  };
  const zones = size && emptyLayout(size).zones;
  const dock = size && dockStyle(size, (zone) => Object.entries(holds).some(([name, held]) => held && zones![name as "myHand"]?.y === zone.y), board.stack.length > 0, !!action && picking(action));
  const folded = !!action && foldedCast === action.cardId;
  const undoable = controller.undoable();
  const canUndo = !!undoable && (undoable.permanents.length > 0 || undoable.cancel);

  const onCard = (id: string) => {
    const pointer = gestures.takePointer();
    // a card a question offers is picked by the first tap
    if (hand.some((c) => c.id === id) && !state.action && !asked?.opened.includes(id)) {
      if (handTap(pointer, raised, id) === "raise") return setRaised(id);
      return play(id);
    }
    setRaised(null);
    if (held.w) return void controller.tapMana(id);
    void controller.tapCard(id, { direct: true });
  };

  const shown = preview ?? (peek.zoom ? gestures.hover?.id : null);
  // nothing lies over the board while a target is aimed at
  const hovered = !shown && !state.menu && gestures.hover && !aimOf(board, state) ? findCard(board, gestures.hover.id) : null;
  const large = shown ? findCard(board, shown) : null;
  const dragged = gestures.drag && findCard(board, gestures.drag.id);
  const wide = size && size.width >= size.height * 0.9 && Math.min(size.width, size.height) >= 500;
  const hidden = [...board.battlefield, ...board.exile].filter((c) => !c.face_up && c.card_name && c.owner === me);
  const stack = slots.stack(props);

  return (
    <div className="game-page" ref={page} {...gestures.bind}>
      <div className="safe-probe" ref={probe} aria-hidden="true" />
      <span hidden data-testid="game-id">
        {board.game_id}
      </span>
      <Board
        view={asked ? (asked.view as unknown as GameView) : drafted(board, state)}
        playable={asked?.playable ?? state.playable}
        order={state.order}
        marks={marks}
        opened={[...(asked?.opened ?? []), ...Object.keys(marks).filter((id) => marks[id] === "chosen"), ...pointedAt(arrowSpecs(board, state))]}
        raised={raised && hand.some((c) => c.id === raised) ? raised : null}
        stops={controller.rules.stops()}
        mainButton={back ?? { label: main.label, meaning: main.meaning, disabled: main.disabled || state.busy > 0 }}
        onMain={back?.onMain ?? (() => void controller.pressMain())}
        onCard={onCard}
        onPlayer={(username) => void controller.tapTarget(username)}
        onZone={(player, zone) => (zone === "graveyard" || zone === "exile") && setViewing({ zone, player })}
        onDecklist={() => setViewing({ zone: "decklist", player: me })}
        onSideboard={() => setViewing({ zone: "sideboard", player: me })}
        onPhase={slots.phase(props)}
        onPassUntil={() => setSheet("until")}
        onUndo={canUndo ? () => void (undoable.cancel ? controller.cancelCast() : controller.undo()) : undefined}
        keepPriority={controller.passing.keepPriority()}
        onKeepPriority={controller.passing.setKeepPriority}
        onMore={() => setSheet("more")}
        onMenu={() => setSheet("more")}
        slots={{
          stack,
          preview: hovered && wide ? <CardPreview card={hovered} width={Math.min(300, size!.width * 0.18)} /> : null,
          buddy: slots.buddy(props),
          log: slots.log(props),
        }}
      />
      {slots.arrows(props)}
      {hovered && !wide && !gestures.drag && size && (
        <div className="hover-preview" style={gestures.hover!.x < size.width / 2 ? { right: 8 } : { left: 8 }}>
          <CardPreview card={hovered} width={Math.min(240, size.width * 0.3)} />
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
      {sheet && <Sheets name={sheet} open={closeSheet} controller={controller} menu={slots.menu(props)} view={(zone) => setViewing({ zone, player: me })} />}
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
      <Toasts notices={state.notices} connection={state.connection} />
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

/** What was refused or done, one message for a few seconds, where it covers
 * neither a card nor the stack. */
function Toasts({ notices, connection }: { notices: { id: number; text: string }[]; connection: string }) {
  const [gone, setGone] = useState(0);
  const list = useRef<HTMLUListElement>(null);
  const last = notices.at(-1)?.id ?? 0;
  useEffect(() => {
    const timer = setTimeout(() => setGone(last), 4000);
    return () => clearTimeout(timer);
  }, [last]);
  const broken = connection !== "ok" && connection !== "idle";
  const text = broken ? connection : last > gone ? notices.at(-1)!.text : null;
  useLayoutEffect(() => placeToast(list.current));
  return (
    <ul className="toasts" data-testid="toast" ref={list}>
      {text && <li data-testid={broken ? "connection" : undefined}>{text}</li>}
    </ul>
  );
}

function placeToast(element: HTMLUListElement | null) {
  if (!element?.firstElementChild) return;
  const boxes = (selector: string) =>
    [...document.querySelectorAll(selector)].flatMap((e) => {
      const r = e.getBoundingClientRect();
      return r.width && r.height ? [{ x: r.x, y: r.y, w: r.width, h: r.height }] : [];
    });
  const at = place(
    { w: innerWidth, h: innerHeight },
    { w: element.offsetWidth, h: element.offsetHeight },
    boxes(".zone .card, .zone .card-back"),
    boxes(".table > button"),
    boxes("[data-testid=phase-strip]")[0],
    boxes("[data-testid=stack-panel], .panel, [data-testid=turn], [data-testid=phase], [data-testid=phase-strip], [data-testid=main-button], .question, .strip"),
  );
  Object.assign(element.style, { left: `${at.x}px`, top: `${at.y}px` });
}
