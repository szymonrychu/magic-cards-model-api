// A finished game, stepped through on the live board, read only. Beside the
// board on a wide screen, under it on an upright one, and in the board's own
// button rail on a lying phone, so that the board never changes its size.
import { useEffect, useRef, useState } from "react";
import { ArrowLayer } from "../arrows/ArrowLayer";
import { arrowSpecs, pointedAt } from "../arrows/specs";
import { Board } from "../board/Board";
import type { Zone } from "../board/PlayerPanel";
import { useBoardBox } from "../board/useBoardBox";
import { emptyState } from "../game/store";
import { replay } from "../logic/replay";
import { CardPreview } from "../play/CardPreview";
import { findCard } from "../play/cards";
import { useCardGestures } from "../play/useCardGestures";
import { StackPanel } from "../stack/StackPanel";
import { EventList, Sheet, TextBoard, Timeline, Words, ZoneCards } from "./parts";
import { useReplay } from "./useReplay";
import "../play/play.css";
import "./replay.css";

const NOTHING = emptyState();
const noop = () => {};

export function ReplayPage({ gameId }: { gameId: string }) {
  const page = useRef<HTMLDivElement>(null);
  const probe = useRef<HTMLDivElement>(null);
  const size = useBoardBox(page, probe);
  const { error, model, step, transport, board: frame, text, loading, act, speed, nextSpeed } = useReplay(gameId);
  const [preview, setPreview] = useState<string | null>(null);
  const [zone, setZone] = useState<{ username: string; zone: Zone } | null>(null);
  const [events, setEvents] = useState(false);
  const [showAll, setShowAll] = useState(false);
  /** A card named in words that is not on the board shown. */
  const [pictured, setPictured] = useState<string | null>(null);
  const gestures = useCardGestures({ onHold: setPreview, onPlay: noop });

  const form = !size ? "bottom" : size.width <= size.height ? "bottom" : size.height < 500 ? "rail" : size.width >= 900 ? "side" : "bottom";
  const seek = (to: number) => act((t, now) => replay.seek(t, to, now));

  useEffect(() => {
    const key = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement;
      if (event.key === "Escape") {
        setPreview(null);
        setPictured(null);
        setZone(null);
        setEvents(false);
      }
      // the slider takes its own arrows; a button or a link only what presses it
      const own = event.key === " " ? "button, input, a" : "input";
      if (target.closest(own) || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === "ArrowLeft") act(replay.back);
      else if (event.key === "ArrowRight") act(replay.forward);
      else if (event.key === " ") act(replay.toggle);
      else return;
      event.preventDefault();
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [act]);

  const board = frame && model ? { ...frame, you: frame.you ?? model.you } : null;
  const me = board?.you ?? model?.you ?? "";
  const { index, count, playing } = transport;
  const lobby = (
    <a className="replay-button lobby" data-testid="replay-lobby" href="/">
      Lobby
    </a>
  );

  // a replay that is not open yet says so in one sentence, and no more
  const closed = error?.status === 409;
  let note: string | null = null;
  if (closed) note = "This replay opens when the game, or its match, is over.";
  else if (error) note = "This replay can not be opened.";
  else if (!model) note = "Opening the replay...";
  else if (!count) note = "This game has nothing to replay.";

  if (note || !model || !step) {
    return (
      <div className="game-page replay-page is-message" ref={page}>
        <div className="safe-probe" ref={probe} aria-hidden="true" />
        <p data-testid="replay-note">{note}</p>
        {error && !closed && <p data-testid="replay-reason">{error.error}</p>}
        {lobby}
      </div>
    );
  }

  const timeline = <Timeline index={index} count={count} turnStarts={model.turnStarts} moments={model.moments} seek={seek} numbers={form === "rail" ? 4 : 10} />;
  const stepButtons = (
    <>
      <button type="button" className="replay-button" data-testid="step-back" aria-label="Step back" disabled={index <= 0} onClick={() => act(replay.back)}>
        &lt;
      </button>
      <button type="button" className="replay-button play" data-testid="play" onClick={() => act(replay.toggle)}>
        {playing ? "Pause" : "Play"}
      </button>
      <button type="button" className="replay-button" data-testid="step-forward" aria-label="Step forward" disabled={index >= count - 1} onClick={() => act(replay.forward)}>
        &gt;
      </button>
    </>
  );
  const speedButton = (
    <button type="button" className="replay-button" data-testid="speed" aria-label={`Speed ${speed}`} onClick={nextSpeed}>
      {speed}
    </button>
  );
  const eventsButton = (
    <button type="button" className="replay-button" data-testid="open-events" onClick={() => setEvents(true)}>
      Events
    </button>
  );
  const position = (
    <span className="position" data-testid="position" data-seq={step.seq}>
      {index + 1}/{count}
    </span>
  );
  const winner = model.review.winner;
  const result = winner ? (winner === me ? "You won" : `${winner.charAt(0).toUpperCase()}${winner.slice(1)} won`) : model.review.drawn ? "Drawn" : "";
  const showCard = (name: string) => {
    const zones = board ? [board.battlefield, ...Object.values(board.hands), board.exile, ...Object.values(board.graveyards)] : [];
    const card = zones.flat().find((c) => c.name === name);
    if (card) setPreview(card.id);
    else setPictured(name);
  };
  const passSwitch = (
    <button type="button" className="replay-button pass-switch" data-testid="show-passes" aria-pressed={showAll} onClick={() => setShowAll(!showAll)}>
      {showAll ? "Fold passes" : "Show all passes"}
    </button>
  );
  const eventList = (
    <>
      {model.review.reconstructed && (
        <p className="text-note" data-testid="reconstructed">
          Rebuilt from the recorded ledger. {model.review.unloadable}
        </p>
      )}
      {!model.moments.length && <p className="text-note">No key moments without an AI review: the timeline shows turns.</p>}
      <EventList
        messages={model.messages}
        lines={model.lines}
        steps={model.steps}
        index={index}
        moments={model.moments}
        you={me}
        seek={seek}
        showAll={showAll}
        onCard={showCard}
      />
    </>
  );

  const rail = form === "rail" && (
    <div className="rail-controls" data-testid="replay-controls">
      <div className="control-row timeline-row">
        {timeline}
        {position}
      </div>
      <div className="control-row">{stepButtons}</div>
      <div className="control-row">
        {lobby}
        {speedButton}
        {eventsButton}
      </div>
    </div>
  );

  const specs = board ? arrowSpecs(board, NOTHING) : [];
  // an ability on the stack is no card: its source is shown
  const ability = board?.stack.find((o) => o.id === preview && o.kind === "ability");
  const large = board && preview ? findCard(board, ability && "source" in ability ? (ability.source?.id ?? "") : preview) : null;
  const hovered = board && !large && gestures.hover && form === "side" ? findCard(board, gestures.hover.id) : null;

  let table = <div className="board replay-wait">Loading the board...</div>;
  if (text) {
    table = (
      <div className={`replay-text${form === "rail" ? " has-rail" : ""}`}>
        <TextBoard row={step.entry} you={me} />
        {rail}
      </div>
    );
  } else if (board) {
    table = (
      <>
        <Board
          view={board as never}
          opened={pointedAt(specs)}
          mainButton={{ label: "" }}
          controls={rail || null}
          openHand
          onCard={setPreview}
          onZone={(username, name) => setZone({ username, zone: name })}
          slots={{
            stack: board.stack.length ? <StackPanel board={board} state={NOTHING} inspect={setPreview} /> : null,
          }}
        />
        <ArrowLayer board={board} specs={specs} aim={null} />
      </>
    );
  }

  return (
    <div className={`game-page replay-page is-${form}`} ref={page} data-testid="replay" onContextMenu={(e) => e.preventDefault()}>
      <div className="safe-probe" ref={probe} aria-hidden="true" />
      <span hidden data-testid="game-id">
        {gameId}
      </span>
      <div className="replay-board" data-loading={loading || undefined} {...gestures.bind}>
        {table}
      </div>

      {form === "bottom" && (
        <div className="replay-dock" data-testid="replay-controls">
          <div className="control-row timeline-row">
            {timeline}
            {position}
          </div>
          <p className="caption" data-testid="caption">
            <Words parts={model.lines.get(step.seq)?.parts ?? []} onCard={showCard} />
          </p>
          <div className="control-row">
            {lobby}
            {stepButtons}
            {speedButton}
            {eventsButton}
          </div>
        </div>
      )}

      {form === "side" && (
        <aside className="replay-side" data-testid="replay-controls">
          <header className="control-row">
            {lobby}
            <span className="result" data-testid="result">
              {result}
            </span>
            {position}
          </header>
          {timeline}
          <div className="control-row">
            {stepButtons}
            {speedButton}
          </div>
          <div className="control-row">{passSwitch}</div>
          {eventList}
        </aside>
      )}

      {events && form !== "side" && (
        <Sheet label="Events" close={() => setEvents(false)}>
          <p className="control-row">
            {lobby}
            <span className="result">{result}</span>
            {passSwitch}
          </p>
          {eventList}
        </Sheet>
      )}
      {zone && board && (
        <Sheet label={`${zone.username} ${zone.zone}`} close={() => setZone(null)}>
          <div className="zone-view" data-testid="zone-view" onClick={(e) => setPreview((e.target as HTMLElement).closest<HTMLElement>("[data-card-id]")?.dataset.cardId?.replace("viewer-", "") ?? null)}>
            <ZoneCards board={board} username={zone.username} zone={zone.zone} />
          </div>
        </Sheet>
      )}
      {hovered && (
        <div className="hover-preview" style={gestures.hover!.x < size!.width / 2 ? { right: 8 } : { left: 8 }}>
          <CardPreview card={hovered} width={Math.min(260, size!.width * 0.18)} />
        </div>
      )}
      {pictured && (
        <>
          <div className="backdrop over-sheet" onClick={() => setPictured(null)} />
          <div className="big-preview" data-testid="named-card">
            <img className="named-card" src={`/api/card-art?name=${encodeURIComponent(pictured)}&size=large`} alt={pictured} />
            <button type="button" className="replay-button" onClick={() => setPictured(null)}>
              Close
            </button>
          </div>
        </>
      )}
      {large && (
        <>
          <div className="backdrop over-sheet" onClick={() => setPreview(null)} />
          <div className="big-preview">
            <CardPreview card={large} width={Math.min(320, size!.width * 0.7, size!.height * 0.45)} />
            <button type="button" className="replay-button" onClick={() => setPreview(null)}>
              Close
            </button>
          </div>
        </>
      )}
    </div>
  );
}
