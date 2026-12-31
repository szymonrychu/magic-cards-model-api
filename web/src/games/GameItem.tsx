// A live game as the lobby and History show it.
import type { ReactNode } from "react";
import { gameAddress, rememberSeat } from "../game/seats";
import { gameTitle, gameWhere, matchText, type GameRow } from "../lobby/model";
import "./games.css";

export function openGame(row: GameRow) {
  rememberSeat(localStorage, { gameId: row.gameId, uid: row.myUid, aiUid: row.aiUid });
  location.assign(gameAddress(row.gameId));
}

export function Resume({ row }: { row: GameRow }) {
  return (
    <button type="button" className="gm-resume" data-testid="resume" onClick={() => openGame(row)}>
      <span>
        <b>Resume</b> {gameTitle(row)}
      </span>
      <span className="gm-mute gm-small">
        {gameWhere(row) || "not started"}
        {row.match && `, ${matchText(row.match)}`}
      </span>
    </button>
  );
}

/** `facts` follow the turn on the second line; `children` are the buttons. */
export function GameItem({ row, facts, children, testId }: { row: GameRow; facts?: ReactNode; children: ReactNode; testId: string }) {
  return (
    <article className="gm-game" data-testid={testId}>
      <div className="gm-grow">
        <div>{gameTitle(row)}</div>
        <div className="gm-facts gm-small gm-mute">
          {(gameWhere(row) || (!row.over && !row.unloadable)) && <span>{gameWhere(row) || "not started"}</span>}
          {row.match && <span>{matchText(row.match)}</span>}
          {facts}
        </div>
        {row.unloadable && !row.over && (
          <div className="gm-small gm-problem">This game was played on an older version of the rules and can not be continued.</div>
        )}
      </div>
      <div className="gm-actions">{children}</div>
    </article>
  );
}
