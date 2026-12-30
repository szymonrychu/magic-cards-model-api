import { useState } from "react";
import { leaveMatch } from "../lobby/matches";
import { Sure } from "../lobby/parts";
import { GameItem, openGame, Resume } from "../games/GameItem";
import { useBox, useLiveGames, usePastGames } from "./hooks";
import { NO_FILTERS, plural } from "./model";
import { FilterBar, Frame, MatchList } from "./parts";

export function HistoryPage() {
  const [filters, setFilters] = useState(NO_FILTERS);
  const past = usePastGames(filters);
  const live = useLiveGames();
  const [refused, setRefused] = useState("");
  const { width, height } = useBox();
  const rows = live.rows ?? [];
  const data = past.data;
  const filtered = Object.values(filters).some(Boolean);
  const none = data && !data.total && !filtered;

  return (
    <Frame screen="history">
      <div className="hi-column">
        {width >= 700 && height >= 500 && rows[0] && <Resume row={rows[0]} />}
        <a className="hi-button" href="/history/statistics" data-testid="open-past">
          Past matches
        </a>
        <h3>Live games{live.rows ? ` (${rows.length})` : ""}</h3>
        {live.error && <p className="hi-note">{live.error}</p>}
        {refused && <p className="hi-note">{refused}</p>}
        {live.rows && !rows.length && <p className="hi-mute">No live games.</p>}
        <ul className="hi-games">
          {rows.map((row) => (
            <li key={row.gameId}>
              <GameItem row={row} testId="live-row">
                <button type="button" onClick={() => openGame(row)}>
                  Open
                </button>
                {row.match?.running && (
                  <Sure
                    label="Leave match"
                    sure="Leave it?"
                    onSure={() =>
                      void leaveMatch(row.match!.id, row.myUid).then(
                        () => {
                          live.refresh();
                          past.reload();
                        },
                        (e: Error) => setRefused(`Could not leave the match: ${e.message}`),
                      )
                    }
                  />
                )}
              </GameItem>
            </li>
          ))}
        </ul>
        <h3>Past games{data && !past.anonymous ? ` (${plural(data.total, "game")})` : ""}</h3>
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
        <p className="about-foot">
          <a className="about-link" href="/#about">
            About
          </a>
        </p>
      </div>
    </Frame>
  );
}
