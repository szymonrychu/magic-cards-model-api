import { useCallback, useEffect, useState } from "react";
import { GameItem, openGame } from "../games/GameItem";
import { lobby } from "../logic/lobby";
import { matchPath } from "../match/route";
import { endGame, forgetGame, games, seatPairs } from "./api";
import { useRestored } from "./hooks";
import { leaveMatch } from "./matches";
import { gameState, gameTitle, type GameRow } from "./model";
import { Sure, Tag } from "./parts";

/** How often the list is asked for again while a game's record is being written. */
const RECORDING_POLL_MS = 10000;

export function useGames() {
  const [rows, setRows] = useState<GameRow[] | null>(null);
  const [error, setError] = useState("");
  const [sessions, setSessions] = useState(false);
  const [practice, setPractice] = useState(false);
  const refresh = useCallback(
    () =>
      games(localStorage).then(
        (found) => {
          setRows(found);
          setError("");
        },
        (e: Error) => setError(`Could not load the games: ${e.message}`),
      ),
    [],
  );
  useEffect(() => {
    void refresh();
    seatPairs().then(
      (r) => {
        setSessions(r.sessions);
        setPractice(!!r.practice);
      },
      () => undefined,
    );
    const back = () => {
      if (!document.hidden) void refresh();
    };
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, [refresh]);
  useRestored(() => void refresh());
  const recording = rows?.some((row) => gameState(row) === "recording");
  useEffect(() => {
    if (!recording) return;
    const timer = setInterval(refresh, RECORDING_POLL_MS);
    return () => clearInterval(timer);
  }, [recording, refresh]);

  const act = (what: (storage: Storage, row: GameRow) => Promise<void>, verb: string) => (row: GameRow) =>
    what(localStorage, row).then(refresh, (e: Error) =>
      setError(`Could not ${verb} the game ${gameTitle(row)}: ${e.message}`),
    );

  const leave = act(async (_, row) => void (await leaveMatch(row.match!.id, row.myUid)), "leave the match of");

  return { rows, error, sessions, practice, leave, end: act(endGame, "end"), forget: act(forgetGame, "forget") };
}

export type Games = ReturnType<typeof useGames>;

/** A game that is still on, newest first. */
export const resumable = (rows: GameRow[] | null) =>
  rows?.find((row) => ["pending", "playing"].includes(gameState(row)) && row.myUid);

export function GamesList({ games }: { games: Games }) {
  const rows = games.rows ?? [];
  return (
    <section className="lb-games" aria-label="Live games">
      <div className="lb-row">
        <h3 className="lb-grow">Live games ({rows.length})</h3>
        <a className="lb-link" href="/history/statistics" data-testid="open-past">
          Past matches
        </a>
      </div>
      {games.error && <p className="lb-note lb-err">{games.error}</p>}
      {games.rows && rows.length === 0 && <p className="lb-mute">No live games.</p>}
      {rows.map((row) => {
        const state = gameState(row);
        const words = {
          pending: "not started",
          playing: "playing",
          recording: games.sessions ? "reviewing..." : "recording plays...",
          over: "over",
          unopenable: "can not be opened",
        }[state];
        return (
          <GameItem
            key={row.gameId}
            row={row}
            testId={`game-${row.gameId}`}
            facts={
              <>
                <Tag>{words}</Tag>
                <span title={row.gameId}>{lobby.shortGameId(row.gameId)}</span>
                {row.createdAt && <span title={row.createdAt}>{lobby.relativeTime(row.createdAt)}</span>}
                {row.model && !games.practice && (
                  <span>
                    {row.model} {row.effort ?? "high"}
                  </span>
                )}
              </>
            }
          >
            {(state === "pending" || state === "playing" || state === "over") && row.myUid && (
              <button type="button" onClick={() => openGame(row)}>
                Open
              </button>
            )}
            {row.match?.running && (state === "over" || state === "recording") && (
              <a className="lb-link" href={matchPath(row.gameId)}>
                Next game
              </a>
            )}
            {row.match?.running ? (
              <Sure label="Leave match" sure="Leave it?" onSure={() => games.leave(row)} />
            ) : (
              (state === "pending" || state === "playing" || state === "unopenable") && (
                <Sure label="End" sure="End it?" onSure={() => games.end(row)} />
              )
            )}
            {/* between two games the match still needs this row */}
            {state === "over" && !row.match?.running && <Sure label="Forget" sure="Forget it?" onSure={() => games.forget(row)} />}
          </GameItem>
        );
      })}
    </section>
  );
}
