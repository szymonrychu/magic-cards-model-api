import { useCallback, useEffect, useState } from "react";
import { rememberSeat, gameAddress } from "../game/seats";
import { lobby } from "../logic/lobby";
import { endGame, forgetGame, games, seatPairs } from "./api";
import { gameState, type GameRow } from "./model";
import { Sure, Tag } from "./parts";

/** How often the list is asked for again while a game's record is being written. */
const RECORDING_POLL_MS = 10000;

export function useGames() {
  const [rows, setRows] = useState<GameRow[] | null>(null);
  const [error, setError] = useState("");
  const [sessions, setSessions] = useState(false);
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
      (r) => setSessions(r.sessions),
      () => undefined,
    );
    const back = () => {
      if (!document.hidden) void refresh();
    };
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, [refresh]);
  const recording = rows?.some((row) => gameState(row) === "recording");
  useEffect(() => {
    if (!recording) return;
    const timer = setInterval(refresh, RECORDING_POLL_MS);
    return () => clearInterval(timer);
  }, [recording, refresh]);

  const act = (what: (storage: Storage, row: GameRow) => Promise<void>, verb: string) => (row: GameRow) =>
    what(localStorage, row).then(refresh, (e: Error) =>
      setError(`Could not ${verb} the game against ${row.opponent ?? row.gameId}: ${e.message}`),
    );

  return { rows, error, sessions, end: act(endGame, "end"), forget: act(forgetGame, "forget") };
}

export type Games = ReturnType<typeof useGames>;

/** A game that is still on, newest first. */
export const resumable = (rows: GameRow[] | null) =>
  rows?.find((row) => ["pending", "playing"].includes(gameState(row)) && row.myUid);

export function openGame(row: GameRow) {
  rememberSeat(localStorage, { gameId: row.gameId, uid: row.myUid, aiUid: row.aiUid });
  location.assign(gameAddress(row.gameId));
}

const where = (row: GameRow) =>
  !row.turn ? "" : `turn ${row.turn}${row.phase ? `, ${row.phase.replaceAll("_", " ").toLowerCase()}` : ""}`;

export function Resume({ row }: { row: GameRow }) {
  return (
    <button type="button" className="lb-resume" data-testid="resume" onClick={() => openGame(row)}>
      <b>Resume</b>
      <span className="lb-mute lb-cut">
        {" "}
        vs {row.opponent ?? "?"}, {where(row) || "not started"}
      </span>
    </button>
  );
}

export function GamesList({ games }: { games: Games }) {
  const rows = games.rows ?? [];
  return (
    <section className="lb-games" aria-label="Live games">
      <h3>Live games ({rows.length})</h3>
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
          <article key={row.gameId} className="lb-game" data-testid={`game-${row.gameId}`}>
            <div className="lb-grow">
              <div className="lb-cut">vs {row.opponent ?? "(unknown)"}</div>
              <div className="lb-row lb-wrap lb-small lb-mute">
                <Tag>{words}</Tag>
                <span>{where(row)}</span>
                <span title={row.gameId}>{lobby.shortGameId(row.gameId)}</span>
                {row.createdAt && <span title={row.createdAt}>{lobby.relativeTime(row.createdAt)}</span>}
                {row.model && (
                  <span>
                    {row.model} {row.effort ?? "high"}
                  </span>
                )}
              </div>
              {row.unloadable && <div className="lb-small lb-problem">{row.unloadable}</div>}
            </div>
            <div className="lb-row">
              {(state === "pending" || state === "playing" || state === "over") && row.myUid && (
                <button type="button" onClick={() => openGame(row)}>
                  Open
                </button>
              )}
              {(state === "pending" || state === "playing" || state === "unopenable") && (
                <Sure label="End" sure="End it?" onSure={() => games.end(row)} />
              )}
              {state === "over" && <Sure label="Forget" sure="Forget it?" onSure={() => games.forget(row)} />}
            </div>
          </article>
        );
      })}
    </section>
  );
}
