import type { ReactNode } from "react";
import { useBox } from "./hooks";
import { deckNamer, matchRows, plural, when, type Filters, type MatchRow } from "./model";
import type { PastGames } from "./hooks";
import "./history.css";

const PHONE_LINKS = [
  ["/", "Home"],
  ["/#decks", "Decks"],
  ["/#deck", "Deck"],
  ["/#match", "Match"],
  ["/?history", "History"],
] as const;
const WIDE_LINKS = [PHONE_LINKS[0], PHONE_LINKS[4]];

/** The navigation around a page: a bottom bar on an upright phone, else on top. */
export function Frame({ screen, children }: { screen: "history" | "past"; children: ReactNode }) {
  const { width, height } = useBox();
  const wide = width >= 700 && height >= 500;
  const phone = Math.min(width, height) < 500;
  const bottom = !wide && height > width;
  const nav = (
    <nav className="hi-nav" aria-label="Pages">
      {(wide ? WIDE_LINKS : PHONE_LINKS).map(([href, label]) => (
        <a key={href} href={href} aria-current={label === "History" ? "page" : undefined}>
          {label}
        </a>
      ))}
    </nav>
  );
  return (
    <main className={`hi-app${phone ? " hi-phone" : ""}`} data-testid={screen}>
      {!bottom && (
        <header className="hi-top">
          {wide && <b>magic-cards-model</b>}
          {nav}
        </header>
      )}
      <div className="hi-body">{children}</div>
      {bottom && nav}
    </main>
  );
}

type Namer = ReturnType<typeof deckNamer>;

function Row({ row, mine, theirs }: { row: MatchRow; mine: Namer; theirs: Namer }) {
  const last = row.games[row.games.length - 1];
  const turns = row.games.map((g) => g.turns ?? "?").join(", ");
  const abandoned = row.games.filter((g) => g.outcome === "abandoned").length;
  const look = row.result === "Won" ? " hi-win" : row.result === "Lost" ? " hi-loss" : "";
  return (
    <li className="hi-game" data-testid="past-row">
      <span className={`hi-tag${look}`}>
        {row.result}
        {row.score && ` ${row.score}`}
      </span>
      <div className="hi-grow">
        <div>
          {mine(last.deck.deck, last.deck.name)} vs {theirs(last.opponent_deck.deck, last.opponent_deck.name)}
        </div>
        <div className="hi-small hi-mute">
          {[
            row.games.length > 1
              ? `${plural(row.games.length, "game")}, turns ${turns}`
              : last.turns
                ? plural(last.turns, "turn")
                : "no turns played",
            row.games.length === 1 && last.match_id && last.game_number ? `game ${last.game_number} of a match` : "",
            row.games.length > 1 && abandoned ? `${abandoned} abandoned` : "",
            when(last.finished_at),
            `against ${last.opponent}`,
            last.ai_model ? `${last.ai_model} ${last.ai_effort ?? ""}`.trim() : "",
          ]
            .filter(Boolean)
            .join(", ")}
        </div>
      </div>
    </li>
  );
}

/** The loaded past matches, with the rest on demand. */
export function MatchList({ past, filters }: { past: PastGames; filters: Filters }) {
  const data = past.data;
  if (!data) return past.error ? null : <p className="hi-mute">Loading...</p>;
  const left = data.total - data.results.length;
  const rows = matchRows(data.results, left > 0, !!filters.outcome);
  const mine = deckNamer(data.decks);
  const theirs = deckNamer(data.opponentDecks);
  return (
    <>
      <ul className="hi-games" aria-busy={past.stale}>
        {rows.map((row) => (
          <Row key={row.key} row={row} mine={mine} theirs={theirs} />
        ))}
      </ul>
      {left > 0 && (
        <button type="button" data-testid="more" disabled={past.busy} onClick={past.more}>
          Show more ({plural(left, "game")} left)
        </button>
      )}
    </>
  );
}

function Select({ label, value, onChange, options }: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: Array<readonly [string, string]>;
}) {
  return (
    <label>
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map(([key, text]) => (
          <option key={key} value={key}>
            {text}
          </option>
        ))}
      </select>
    </label>
  );
}

export function FilterBar({ past, filters, onChange, outcome }: {
  past: PastGames;
  filters: Filters;
  onChange: (filters: Filters) => void;
  outcome?: boolean;
}) {
  const mine = past.data?.decks ?? [];
  const theirs = past.data?.opponentDecks ?? [];
  const options = (all: string, decks: typeof mine) => [
    ["", all] as const,
    ...decks.map((d) => [d.deck ?? "", deckNamer(decks)(d.deck, d.name)] as const),
  ];
  const set = (key: keyof Filters) => (value: string) => onChange({ ...filters, [key]: value });
  return (
    <div className={`hi-panel hi-filters${outcome ? " hi-four" : ""}`} data-testid="filters">
      <Select label="My deck" value={filters.deck} onChange={set("deck")} options={options("All my decks", mine)} />
      <Select
        label="Opponent deck"
        value={filters.opponentDeck}
        onChange={set("opponentDeck")}
        options={options("All opponents", theirs)}
      />
      <Select
        label="Period"
        value={filters.days}
        onChange={set("days")}
        options={[
          ["", "All time"],
          ["90", "Last 90 days"],
          ["30", "Last 30 days"],
          ["7", "Last 7 days"],
        ]}
      />
      {outcome && (
        <Select
          label="Result"
          value={filters.outcome}
          onChange={set("outcome")}
          options={[
            ["", "All results"],
            ["won", "Won games"],
            ["lost", "Lost games"],
            ["drawn", "Drawn games"],
            ["abandoned", "Abandoned games"],
          ]}
        />
      )}
    </div>
  );
}
