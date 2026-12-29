import { useEffect, useState, type ReactNode } from "react";
import { usePractice } from "../lobby/hooks";
import { statistics } from "./api";
import { Bar, Grid, TimeChart } from "./charts";
import { signedOut, useBox, usePastGames } from "./hooks";
import { MIN_GAMES, NO_FILTERS, bucketLabels, deckNamer, percent, plural, rate, type Filters, type Statistics } from "./model";
import { FilterBar, Frame, MatchList } from "./parts";

function useStatistics(filters: Filters) {
  const [answer, setAnswer] = useState<{ filters: Filters; data?: Statistics; error?: string } | null>(null);
  useEffect(() => {
    let stale = false;
    statistics(filters).then(
      (data) => !stale && setAnswer({ filters, data }),
      (e: Error & { status?: number }) =>
        !stale && !signedOut(e) && setAnswer({ filters, error: `Could not load the statistics: ${e.message}` }),
    );
    return () => {
      stale = true;
    };
  }, [filters]);
  return { data: answer?.data, error: answer?.error, stale: answer?.filters !== filters };
}

function Panel({ title, id, children }: { title: string; id: string; children: ReactNode }) {
  return (
    <section className="hi-panel hi-col" data-testid={id}>
      <h3>{title}</h3>
      {children}
    </section>
  );
}

function Average({ title, unit, games, average, digits }: {
  title: string;
  unit: string;
  games: number;
  average: number | null;
  digits: number;
}) {
  return (
    <Panel title={title} id={`average-${unit}`}>
      {games < MIN_GAMES || average === null ? (
        <div className="hi-num hi-few-text">not enough games</div>
      ) : (
        <div className="hi-num">
          {average.toFixed(digits)} <span className="hi-small hi-mute">{unit}</span>
        </div>
      )}
      <div className="hi-small hi-mute">over {plural(games, "game")}</div>
    </Panel>
  );
}

export function StatsPage() {
  const [filters, setFilters] = useState(NO_FILTERS);
  const past = usePastGames(filters);
  const stats = useStatistics(filters);
  const practice = usePractice();
  const { width, height } = useBox();
  const columns = width >= 1500 && height >= 500 ? 3 : width >= 700 ? 2 : 1;
  const data = stats.data;
  const listed = past.data;
  const filtered = Object.values(filters).some(Boolean);

  const back = (
    <div className="hi-row">
      <a className="hi-button" href="/history" data-testid="back">
        Back to History
      </a>
      <h2>Past matches</h2>
    </div>
  );
  let body;
  if (past.anonymous)
    body = (
      <p className="hi-note" data-testid="signed-out">
        Statistics are kept for a login. Sign in to see yours.
      </p>
    );
  else if (!listed || !data) body = <p className="hi-mute">{stats.error ?? past.error ?? "Loading..."}</p>;
  else if (!listed.total && !filtered)
    body = (
      <p className="hi-panel" data-testid="empty">
        No finished games yet. <a href="/">Start one.</a>
      </p>
    );
  else if (!listed.total)
    body = (
      <div className="hi-panel hi-col" data-testid="no-match">
        <p>No matches for these filters.</p>
        <button type="button" className="hi-go" onClick={() => setFilters(NO_FILTERS)}>
          Clear filters
        </button>
      </div>
    );
  else {
    const myName = deckNamer(listed.decks);
    const theirName = deckNamer(listed.opponentDecks);
    const mine = data.by_deck.map((d) => [d.deck, myName(d.deck, d.name)] as [string | null, string]);
    const theirs = data.by_opponent_deck.map((d) => [d.deck, theirName(d.deck, d.name)] as [string | null, string]);
    const all = data.overall;
    const share = rate(all);
    const overall = (
      <Panel title="Win rate" id="overall">
        {data.matches.matches > 0 && (
          <div className="hi-small" data-testid="match-record">
            Matches: {data.matches.wins} won, {data.matches.matches - data.matches.wins} lost ({data.matches.matches})
          </div>
        )}
        {share === null ? (
          <>
            <div className="hi-num hi-few-text">not enough games</div>
            <div className="hi-small hi-mute">
              {plural(all.games, "game")}, {MIN_GAMES} needed
            </div>
          </>
        ) : (
          <>
            <div className="hi-num">{share}%</div>
            <div className="hi-small hi-mute">
              {all.wins} won of {plural(all.games, "game")}
              {all.draws ? `, ${all.draws} drawn` : ""}
            </div>
            {all.low !== null && all.high !== null && (
              <div className="hi-small hi-mute">
                With {all.games} games the true rate is likely between {percent(all.low)}% and {percent(all.high)}%.
              </div>
            )}
          </>
        )}
      </Panel>
    );
    const head = (
      <>
        {overall}
        <div className="hi-pair">
          <Average title="Average turns" unit="turns" digits={1} games={data.turns.games} average={data.turns.average} />
          <Average title="Average length" unit="min" digits={0} games={data.minutes.games} average={data.minutes.average} />
        </div>
      </>
    );
    const playDraw = (
      <Panel title="On the play / on the draw" id="play-draw">
        <Bar label="On the play" tally={data.on_the_play} />
        <Bar label="On the draw" tally={data.on_the_draw} />
      </Panel>
    );
    const time = (
      <Panel title="Win rate over time" id="over-time">
        <TimeChart buckets={data.over_time} labels={bucketLabels(data.over_time.map((b) => b.start), filters.days)} />
        <div className="hi-small hi-mute">
          Dashed line is 50%. n is the number of games. Under {MIN_GAMES}, no percentage.
        </div>
      </Panel>
    );
    const grid = (
      <Panel title="Deck against deck" id="grid">
        <Grid
          matchups={data.matchups}
          mine={mine}
          theirs={theirs}
          onPick={(deck, opponentDeck) => setFilters({ ...filters, deck, opponentDeck })}
        />
      </Panel>
    );
    const decks = (
      <>
        <Panel title="By my deck" id="by-deck">
          {data.by_deck.map((d) => (
            <Bar key={String(d.deck)} label={myName(d.deck, d.name)} tally={d} />
          ))}
        </Panel>
        <Panel title="By opponent deck" id="by-opponent">
          {data.by_opponent_deck.map((d) => (
            <Bar key={String(d.deck)} label={theirName(d.deck, d.name)} tally={d} />
          ))}
        </Panel>
        {!practice && (
          <Panel title="By AI model" id="by-model">
            {data.by_model.length ? (
              data.by_model.map((m) => (
                <Bar key={`${m.model} ${m.effort}`} label={`${m.model} ${m.effort ?? ""}`.trim()} tally={m} />
              ))
            ) : (
              <p className="hi-mute">No games against an AI.</p>
            )}
          </Panel>
        )}
      </>
    );
    const groups =
      columns === 3
        ? [[head, playDraw], [time, grid], [decks]]
        : columns === 2
          ? height < 500
            ? [[head, playDraw], [time], [grid], [decks]]
            : [[head, playDraw, decks], [time, grid]]
          : [[head, time, playDraw, decks, grid]];
    body = (
      <>
        {Math.min(width, height) < 500 && (
          <a className="hi-button" href="#matches">
            Go to the matches
          </a>
        )}
        <p className="hi-small hi-mute">
          Win rates count games: a best of three is 2 or 3 games. Abandoned games are listed and not counted.
        </p>
        {stats.error && <p className="hi-note">{stats.error}</p>}
        <div className={`hi-stats hi-c${columns}`} aria-busy={stats.stale}>
          {groups.map((group, i) => (
            <div key={i} className="hi-col">
              {group.map((part, j) => (
                <div key={j} className="hi-col">
                  {part}
                </div>
              ))}
            </div>
          ))}
        </div>
        <h3 id="matches">Matches ({plural(listed.total, "game")})</h3>
        <MatchList past={past} filters={filters} />
      </>
    );
  }

  return (
    <Frame screen="past">
      <div className="hi-wide">
        {back}
        {!past.anonymous && listed && (listed.total > 0 || filtered) && (
          <FilterBar past={past} filters={filters} onChange={setFilters} />
        )}
        {body}
      </div>
    </Frame>
  );
}
