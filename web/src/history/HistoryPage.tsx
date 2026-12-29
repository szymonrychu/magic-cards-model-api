import { useState } from "react";
import { gameAddress, rememberSeat } from "../game/seats";
import type { LobbyRow } from "../logic/lobby";
import { useBox, useLiveGames, usePastGames } from "./hooks";
import { NO_FILTERS, plural } from "./model";
import { FilterBar, Frame, MatchList } from "./parts";

function open(row: LobbyRow) {
  rememberSeat(localStorage, { gameId: row.gameId, uid: row.myUid, aiUid: row.aiUid });
  location.assign(gameAddress(row.gameId));
}

const where = (row: LobbyRow) =>
  !row.turn ? "Not started" : `Turn ${row.turn}${row.phase ? `, ${row.phase.replaceAll("_", " ").toLowerCase()}` : ""}`;

export function HistoryPage() {
  const [filters, setFilters] = useState(NO_FILTERS);
  const past = usePastGames(filters);
  const live = useLiveGames();
  const { width, height } = useBox();
  const rows = live.rows ?? [];
  const data = past.data;
  const filtered = Object.values(filters).some(Boolean);
  const none = data && !data.total && !filtered;

  return (
    <Frame screen="history">
      <div className="hi-column">
        {width >= 700 && height >= 500 && rows[0] && (
          <button type="button" className="hi-resume" data-testid="resume" onClick={() => open(rows[0])}>
            <b>Resume</b>
            <span className="hi-mute">
              vs {rows[0].opponent ?? "?"}, {where(rows[0]).toLowerCase()}
            </span>
          </button>
        )}
        <a className="hi-button" href="/?past" data-testid="open-past">
          Past matches
        </a>
        <h3>Live games{live.rows ? ` (${rows.length})` : ""}</h3>
        {live.error && <p className="hi-note">{live.error}</p>}
        {live.rows && !rows.length && <p className="hi-mute">No live games.</p>}
        <ul className="hi-games">
          {rows.map((row) => (
            <li key={row.gameId} className="hi-game" data-testid="live-row">
              <div className="hi-grow">
                <div>vs {row.opponent ?? "(unknown)"}</div>
                <div className="hi-small hi-mute">{where(row)}</div>
              </div>
              <button type="button" onClick={() => open(row)}>
                Open
              </button>
            </li>
          ))}
        </ul>
        <h3>Finished{data && !past.anonymous ? ` (${plural(data.total, "game")})` : ""}</h3>
        {past.error && <p className="hi-note">{past.error}</p>}
        {past.anonymous ? (
          <p className="hi-note" data-testid="signed-out">
            Past matches are kept for a login. Sign in to see yours.
          </p>
        ) : none ? (
          <p className="hi-mute" data-testid="empty">
            No finished games yet. <a href="/">Start one.</a>
          </p>
        ) : (
          <>
            {data && <FilterBar past={past} filters={filters} onChange={setFilters} outcome />}
            {data && !data.total && (
              <div className="hi-panel hi-col" data-testid="no-match">
                <p>No games for these filters.</p>
                <button type="button" className="hi-go" onClick={() => setFilters(NO_FILTERS)}>
                  Clear filters
                </button>
              </div>
            )}
            <MatchList past={past} filters={filters} />
          </>
        )}
      </div>
    </Frame>
  );
}
