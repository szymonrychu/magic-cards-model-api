import { useEffect, useRef, useState } from "react";
import type { Board } from "../api/types";
import { SEND_MS, type Controller } from "../game/controller";
import { gameAddress, rememberSeat } from "../game/seats";
import type { State } from "../game/store";
import { config, http } from "../logic/api";
import { uiOf } from "../menu/ui";
import { seatPairs } from "../lobby/api";
import { chosenPair } from "../lobby/model";
import { useSeats } from "../menu/useSeats";
import { resultOf } from "./result";
import { nextGamePath } from "./target";
import "./gameover.css";
import { Markdown } from "../prose/Markdown";

type Match = { match_id: string; status: string; games: { game_id: string; game_number: number }[] };
/** The match this game is in; null when it is a game on its own. */
type InMatch = Match | null;
const AGAIN_MS = 3000;

/** Undefined when it could not be read: that is not "no match". */
async function findMatch(gameId: string): Promise<InMatch | undefined> {
  try {
    // a plain read: without a login there are no matches, and no sign-in to go to
    const response = await fetch(`${config.apiBase()}/me/matches`, { cache: "no-store" });
    if (response.status === 401 || response.status === 404) return null;
    if (!response.ok) return undefined;
    const { matches } = (await response.json()) as { matches: Match[] };
    return matches.find((m) => m.games.some((g) => g.game_id === gameId)) ?? null;
  } catch {
    return undefined;
  }
}

type Seat = { player: string; role?: string; agent?: { model?: string; effort?: string } | null; decklist?: string | null };

function open(seat: { gameId: string; uid: string | null; aiUid: string | null }) {
  rememberSeat(localStorage, seat);
  location.assign(gameAddress(seat.gameId));
}

type Listed = { game_id: string; players: string[]; is_over: boolean; seats: Record<string, string> };
/** The games there were before the first ask: a new one is the answer that got lost. */
type Asked = { current: Set<string> | null };

/** The same decks and settings again: a new match, or a new game when this
 * one was on its own. */
async function rematch(board: Board, uid: string, match: InMatch, asked: Asked) {
  if (match) {
    const next = await http.api<{ game_id: string; seat_uid: string }>(
      "POST",
      http.withUid(`${config.apiBase()}/matches/${match.match_id}/rematch`, uid),
    );
    return open({ gameId: next.game_id, uid: next.seat_uid, aiUid: null });
  }
  const { seats } = await http.api<{ seats: Seat[] }>("GET", http.withUid(`${config.lobbyBase()}/games/${board.game_id}/seats`, uid));
  // a past model is not asked for directly: the lobby's rule names the one to use
  const listed = seats.some((s) => s.role !== "advisor" && s.agent) ? await seatPairs() : null;
  const pairFor = ({ model, effort }: NonNullable<Seat["agent"]>) =>
    listed && !listed.practice ? chosenPair(listed.pairs, model && effort ? { model, effort } : undefined) : undefined;
  const players = seats
    .filter((s) => s.role !== "advisor")
    .map((s) => ({
      username: s.player,
      decklist_text: s.decklist,
      ai: !!s.agent,
      buddy: seats.some((other) => other.role === "advisor" && other.player === s.player),
      ...(s.agent ? pairFor(s.agent) : {}),
    }));
  if (players.some((p) => !p.decklist_text)) throw new Error("the decks of this game can no longer be read");
  const ai = players.find((p) => p.ai);
  const go = (gameId: string, uids: Record<string, string>) =>
    open({ gameId, uid: uids[board.you!], aiUid: ai ? uids[ai.username] : null });
  const { games } = await http.api<{ games: Listed[] }>("GET", `${config.lobbyBase()}/games`);
  if (asked.current) {
    const lost = games.find(
      (g) => !asked.current!.has(g.game_id) && !g.is_over && g.seats[board.you!] && players.every((p) => g.players.includes(p.username)),
    );
    if (lost) return go(lost.game_id, lost.seats);
  }
  asked.current ??= new Set(games.map((g) => g.game_id));
  const made = await http.api<{ game_id: string; seat_uids: Record<string, string> }>("POST", `${config.lobbyBase()}/games`, { players });
  go(made.game_id, made.seat_uids);
}

export function GameOver({ controller, board }: { controller: Controller; board: Board }) {
  const [match, setMatch] = useState<InMatch | undefined>(undefined);
  const [hidden, setHidden] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const gameId = board.game_id;
  const seats = useSeats(controller);
  const asked = useRef<Set<string> | null>(null);
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined;
    let gone = false;
    const read = () =>
      void findMatch(gameId).then((found) => {
        if (gone) return;
        if (found === undefined) timer = setTimeout(read, AGAIN_MS);
        else setMatch(found);
      });
    read();
    return () => {
      gone = true;
      clearTimeout(timer);
    };
  }, [gameId]);

  if (hidden) {
    return (
      <button type="button" className="result-chip" data-testid="show-result" onClick={() => setHidden(false)}>
        Result
      </button>
    );
  }
  const { title, reason } = resultOf(board);
  const running = match?.status === "playing" || match?.status === "between";
  const known = match !== undefined;
  const again = () => {
    setBusy(true);
    setError(null);
    const late = new Promise<never>((_, fail) => setTimeout(() => fail(new Error("No answer. Try again.")), SEND_MS));
    Promise.race([rematch(board, controller.uid!, match ?? null, asked), late]).catch((failed: Error) => {
      setError(failed.message);
      setBusy(false);
    });
  };
  return (
    <>
      <div className="backdrop" />
      <div className="sheet game-over" role="dialog" aria-label="Game over" data-testid="game-over">
        <h2>{title}</h2>
        <p>{reason}</p>
        <dl>
          {board.players.map((p) => (
            <div key={p.username}>
              <dt>{p.username === board.you ? "You" : p.username}</dt>
              <dd>{p.life} life</dd>
            </div>
          ))}
        </dl>
        {error && <p className="error">{error}</p>}
        <div className="over-actions">
          {/* a running match keeps the replay closed */}
          {known && !running && <a href={`/${gameId}/replay`}>Replay</a>}
          {seats?.ai && (
            <button type="button" data-testid="review-open" onClick={() => uiOf(controller).set({ dialog: "review" })}>
              Review
            </button>
          )}
          <a href="/">Lobby</a>
          <button type="button" onClick={() => setHidden(true)}>
            Show board
          </button>
          {running && (
            <button type="button" className="primary" data-testid="next-game" onClick={() => location.assign(nextGamePath(gameId))}>
              Next game
            </button>
          )}
          {known && !running && board.you && controller.uid && (
            <button type="button" className="primary" data-testid="rematch" disabled={busy} onClick={again}>
              {busy ? "Starting..." : "Rematch"}
            </button>
          )}
        </div>
      </div>
    </>
  );
}

/** The AI's review of the player's play, written after the game. */
export function Review({ controller, state }: { controller: Controller; state: State }) {
  const you = state.board?.you;
  const gameId = controller.gameId;
  const fromLog = [...state.log.entries].reverse().find((e) => e.action === "ai_review" && e.detail?.player === you)?.detail?.text as string | undefined;
  const failed = state.log.entries.some((e) => e.action === "ai_review_failed" && e.detail?.player === you);
  const [fromMatch, setFromMatch] = useState<{ text: string | null; failed: boolean } | null>(null);
  useEffect(() => {
    void findMatch(gameId).then(async (match) => {
      const number = match?.games.find((g) => g.game_id === gameId)?.game_number;
      if (!match || !number) return;
      const path = `${config.apiBase()}/matches/${match.match_id}/games/${number}/review`;
      const answer = await fetch(controller.uid ? http.withUid(path, controller.uid) : path, { cache: "no-store" });
      if (answer.ok) setFromMatch((await answer.json()) as { text: string | null; failed: boolean });
    });
  }, [controller, gameId, state.log.lastSeq]);
  const text = fromMatch?.text ?? fromLog;
  if (text) return <Markdown testId="review-text" text={text} />;
  return <p>{fromMatch?.failed || failed ? "No review of this game could be written." : "No review yet. It appears here once it is written."}</p>;
}
