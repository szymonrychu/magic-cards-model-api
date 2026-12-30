/** The page between two games of a best of three, and after its last one. */
import { useCallback, useEffect, useState, type ReactNode } from "react";
import type { MatchReview, MatchView } from "../api/schema.gen";
import type { ApiError } from "../lobby/api";
import { useRestored, useScreenBox } from "../lobby/hooks";
import { parseDeck, total } from "../lobby/model";
import { Modal, Sure } from "../lobby/parts";
import { lobby } from "../logic/lobby";
import { DeadEnd } from "../nav/DeadEnd";
import { Nav } from "../nav/Nav";
import { Markdown } from "../prose/Markdown";
import { again, enterGame, findMatch, leave, nextGame, putBoards, putPlayOrDraw, readMatch, readReview, type Found } from "./api";
import { Boarding, type Layout } from "./Boarding";
import { changeLine, deckText, illegal, keepDraft, loadBoards, boardKey, mainChanges, move, opening, sameBoards, startNext, type Zone } from "./model";
import { replayPath } from "./route";
import "../lobby/lobby.css";
import "./match.css";

const NO_MATCH = "This game is not part of a match of yours.";
/** While the AI's answer is awaited. */
const ANSWER_POLL_MS = 2000;
const REVIEW_POLL_MS = 5000;
/** A review that is not there by then is not coming. */
const REVIEW_WAIT_MS = 600000;

const words = (e: unknown) => {
  const error = e as ApiError;
  const detail = error.detail as { message?: string }[] | { reason?: string } | undefined;
  if (Array.isArray(detail)) return detail.map((d) => d.message).join("; ");
  if (detail && typeof detail === "object" && detail.reason) return lobby.waitPopupModel(detail as never, true).text;
  return error.message;
};
function useReview(found: Found | null, game: number | null) {
  const [review, setReview] = useState<MatchReview | null>(null);
  const [gaveUp, setGaveUp] = useState<number | null>(null);
  useEffect(() => {
    if (!found || !game) return;
    let stale = false;
    let timer: ReturnType<typeof setTimeout>;
    const until = Date.now() + REVIEW_WAIT_MS;
    const ask = async () => {
      const answer = await readReview(found, game).catch(() => null);
      if (stale) return;
      if (answer) setReview(answer);
      if (answer?.text || answer?.failed) return;
      if (Date.now() < until) timer = setTimeout(ask, REVIEW_POLL_MS);
      else setGaveUp(game);
    };
    void ask();
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [found, game]);
  const current = review?.game_number === game ? review : null;
  return current?.text ?? (current?.failed || gaveUp === game ? "There is no review of this game." : null);
}

function Review({ text, game }: { text: string | null; game: number }) {
  return (
    <section className="mt-review" data-testid="review">
      <h3>Review of game {game}</h3>
      {text ? <Markdown text={text} /> : <p className="lb-mute">Being written...</p>}
    </section>
  );
}

export function MatchPage({ gameId }: { gameId: string }) {
  const [found, setFound] = useState<Found | null>(null);
  const [view, setView] = useState<MatchView | null>(null);
  const [error, setError] = useState("");
  const [waiting, setWaiting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [sheet, setSheet] = useState(false);
  const [changes, setChanges] = useState(0);
  const { width, height } = useScreenBox();
  const phone = Math.min(width, height) < 500;
  const side = width >= 700;
  const short = height < 500;
  const layout: Layout = !side ? (height > width ? "tabs" : "flow") : short ? "split" : width >= 1000 ? "fit" : "flow";

  const failed = (e: unknown) => {
    setError(words(e));
    setBusy(false);
  };

  useEffect(() => {
    findMatch(gameId).then(
      async (match) => {
        if (!match) return setError(NO_MATCH);
        setFound(match);
        setView(await readMatch(match));
      },
      (e) => setError(words(e)),
    ).catch((e) => setError(words(e)));
  }, [gameId]);

  const read = useCallback(() => (found ? readMatch(found).then(setView, (e) => setError(words(e))) : undefined), [found]);
  useRestored(() => {
    setBusy(false);
    void read();
  });
  useEffect(() => {
    const back = () => {
      if (!document.hidden) void read();
    };
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, [read]);

  const between = view?.status === "between";
  const over = view?.status === "won" || view?.status === "lost" || view?.status === "abandoned";
  const number = view?.next_game_number ?? null;
  const last = [...(view?.games ?? [])].reverse().find((g) => g.outcome);
  // only a game that ended has a review, and only an AI writes one
  const ended = [...(view?.games ?? [])].reverse().find((g) => g.outcome && g.outcome !== "abandoned");
  const reviewed = view?.ai && (between || over) ? (ended?.game_number ?? null) : null;
  const review = useReview(found, reviewed);

  // another window of this match keeps its list under the same key
  const matchId = view?.match_id;
  useEffect(() => {
    if (!matchId) return;
    const other = (e: StorageEvent) => {
      if (e.key === boardKey(matchId)) setChanges((n) => n + 1);
    };
    addEventListener("storage", other);
    return () => removeEventListener("storage", other);
  }, [matchId]);
  // `changes` asks the storage again after a move
  void changes;
  const boards = between && view?.decklist && number ? loadBoards(localStorage, view.match_id, number, view.decklist) : null;
  const keep = (text: string) => {
    keepDraft(localStorage, view!.match_id, number!, text);
    setError("");
    setWaiting(false);
    setChanges((n) => n + 1);
  };
  const moveCard = (name: string, from: Zone) => keep(deckText(move(boards!, name, from)));

  const start = useCallback(async (match: Found, game: number, text: string, awaited = false) => {
    setBusy(true);
    setError("");
    const started = await startNext(
      { put: () => putBoards(match, game, text), next: () => nextGame(match, game), read: () => readMatch(match) },
      awaited,
    );
    if ("game" in started) {
      await enterGame(started.game);
      return;
    }
    setWaiting("waiting" in started);
    if ("error" in started) {
      if (started.view) setView(started.view);
      setError(words(started.error));
    }
    setBusy(false);
  }, []);

  const text = boards ? deckText(boards) : "";
  const awaited = between && view?.ai_answer === "awaited";
  useEffect(() => {
    if (!found || !(awaited || waiting) || busy) return;
    const timer = setTimeout(() => {
      readMatch(found).then(
        (next) => {
          setView(next);
          if (!waiting) return;
          if (next.status === "playing") void enterGame(next);
          else if (next.status !== "between") setWaiting(false);
          else if (next.ai_answer !== "awaited") void start(found, next.next_game_number!, text);
        },
        (e) => {
          // a new object, so that the next try is scheduled
          setView((same) => same && { ...same });
          setError(words(e));
        },
      );
    }, ANSWER_POLL_MS);
    return () => clearTimeout(timer);
  }, [found, awaited, waiting, busy, view, text, start]);

  const wide = width >= 700 && height >= 500;
  const frame = (title: ReactNode, body: ReactNode) => (
    <main className={`lobby-app mt-app${phone ? " lb-phone" : ""}`} data-testid="match-page">
      <header className="lb-top">
        <div className="lb-grow mt-title">{title}</div>
        {wide ? (
          <Nav current="match" wide />
        ) : (
          <a className="lb-link" href="/">
            Lobby
          </a>
        )}
      </header>
      {body}
    </main>
  );

  if (!view || !found) {
    return frame(
      <b>Best of three</b>,
      <div className="lb-body">
        {error ? <DeadEnd text={error === NO_MATCH ? NO_MATCH : "The match could not be loaded."} retry /> : <p className="lb-mute">Loading the match...</p>}
      </div>,
    );
  }

  const them = view.opponent;
  const draws = view.draws ? `, ${view.draws} drawn` : "";
  const score = (
    <b data-testid="score">
      You {view.wins} - {view.losses} {them}
      {draws}
    </b>
  );
  const outcome = !last
    ? ""
    : { won: `You won game ${last.game_number}.`, lost: `${them} won game ${last.game_number}.`, drawn: `Game ${last.game_number} was drawn.`, abandoned: `Game ${last.game_number} was abandoned.` }[last.outcome!];
  const leaveMatch = <Sure label="Leave match" sure="Leave it?" onSure={() => void leave(found).then(setView, failed)} />;
  const alert = error && (
    <p className="lb-note lb-err" role="alert">
      {error}
    </p>
  );
  const sheetButton = reviewed !== null && (
    <button type="button" data-testid="open-review" onClick={() => setSheet(true)}>
      Review{review ? "" : "..."}
    </button>
  );
  const reviewSheet = sheet && reviewed !== null && (
    <Modal label="Review" onClose={() => setSheet(false)}>
      <div className="lb-sheet">
        <div className="lb-row lb-sheet-head">
          <b className="lb-grow">Review</b>
          <button type="button" onClick={() => setSheet(false)}>
            Close
          </button>
        </div>
        <div className="lb-sheet-body lb-scroll">
          <Review text={review} game={reviewed} />
        </div>
      </div>
    </Modal>
  );

  if (over) {
    const result = view.status === "won" ? "You won the match" : view.status === "lost" ? `${them} won the match` : "Match abandoned";
    const actions = (
      <div className="lb-row mt-actions">
        <button
          type="button"
          className="lb-go lb-grow"
          disabled={busy}
          onClick={() => {
            setBusy(true);
            setError("");
            again(found).then(enterGame).catch(failed);
          }}
        >
          {busy ? "Starting..." : "Rematch"}
        </button>
        <a className="lb-link lb-grow" href="/">
          Lobby
        </a>
      </div>
    );
    return frame(
      <>
        <b data-testid="result">{result}</b> {score}
      </>,
      <>
        <div className="lb-body lb-scroll">
          <div className={side ? "mt-over mt-two" : "mt-over"}>
            <section className="lb-panel lb-col">
              <h3>Games</h3>
              {view.games.map((game) => (
                <div key={game.game_id} className="lb-row mt-game">
                  <span className="lb-grow">
                    Game {game.game_number}: {game.outcome ?? "not finished"}
                    {game.turns ? `, ${game.turns} turns` : ""}
                  </span>
                  <a className="lb-link" href={replayPath(game.game_id)}>
                    Replay
                  </a>
                </div>
              ))}
              {alert}
            </section>
            {reviewed !== null && (
              <div className="lb-panel">
                <Review text={review} game={reviewed} />
              </div>
            )}
          </div>
        </div>
        <div className="mt-bar">{actions}</div>
      </>,
    );
  }

  if (!between || !boards) {
    const current = view.games[view.games.length - 1];
    return frame(
      score,
      <div className="lb-body lb-col">
        <p>Game {current?.game_number} is being played.</p>
        {alert}
        <button type="button" className="lb-go" onClick={() => void enterGame(view)}>
          Open game {current?.game_number}
        </button>
        {leaveMatch}
      </div>,
    );
  }

  const reason = illegal(boards);
  const mine = view.chooser === view.player;
  const first = view.on_the_play ?? true;
  const choose = (on: boolean) => void putPlayOrDraw(found, number!, on).then(setView, failed);
  const original = parseDeck(view.registered_decklist);
  const changed = mainChanges(original, boards);

  const choice = (
    <div className="mt-choice" data-testid="opening">
      <p className="lb-small">{opening(view)}</p>
      {mine && (
        <div className="lb-row">
          {[true, false].map((on) => (
            <button key={String(on)} type="button" className="lb-grow" aria-pressed={first === on} onClick={() => choose(on)}>
              {on ? "Play first" : "Draw"}
            </button>
          ))}
        </div>
      )}
      {changed.size > 0 && (
        <p className="lb-small mt-changes lb-scroll" data-testid="changes">
          {changeLine(changed)}
        </p>
      )}
      <p className={reason ? "lb-small lb-problem" : "lb-small lb-mute"} data-testid="counts">
        Main {total(boards.main)}, sideboard {total(boards.side)}
        {view.ai_answer && (
          <span data-testid="ai-answer">
            . {view.ai_answer === "awaited" ? `${them} is still getting ready.` : `${them} is ready.`}
          </span>
        )}
      </p>
    </div>
  );
  const reset = (
    <button
      type="button"
      data-testid="reset"
      disabled={sameBoards(boards, original)}
      onClick={() => keep(deckText(original))}
    >
      Registered list
    </button>
  );
  const go = (
    <>
      {(reason || waiting) && (
        <p className={reason ? "lb-note lb-err" : "lb-note lb-warn"} role="status" data-testid="start-note">
          {reason || `Waiting for ${them}'s answer. Game ${number} starts by itself.`}
        </p>
      )}
      {alert}
      <button
        type="button"
        className="lb-go mt-start"
        data-testid="start-next"
        disabled={!!reason || waiting || busy}
        onClick={() => void start(found, number!, text, awaited)}
      >
        {waiting ? "Waiting..." : busy ? "Starting..." : `Start game ${number}`}
      </button>
    </>
  );

  return frame(
    <>
      {score}
      <span className="lb-small lb-mute">
        {outcome} Game {number} next.
      </span>
    </>,
    <>
      <div className="mt-body">
        <div className={`mt-deck mt-deck-${layout} lb-scroll`}>
          <Boarding boards={boards} changed={changed} onMove={moveCard} locked={busy} layout={layout} touch={phone} />
        </div>
        {side ? (
          <aside className="mt-side">
            <div className="mt-side-scroll lb-scroll">
              {choice}
              {reset}
              {short ? sheetButton : reviewed !== null && <Review text={review} game={reviewed} />}
              {leaveMatch}
            </div>
            <div className="mt-go">{go}</div>
          </aside>
        ) : (
          <div className="mt-bar">
            {choice}
            <div className="lb-row lb-wrap mt-tools">
              {reset}
              {sheetButton}
              {leaveMatch}
            </div>
            {go}
          </div>
        )}
      </div>
      {reviewSheet}
    </>,
  );
}
