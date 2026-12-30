import { useEffect, useRef, useState, type ReactNode } from "react";
import { SEND_MS } from "../game/controller";
import { lostGame, type Asked } from "../game/lost";
import { rememberSeat, gameAddress } from "../game/seats";
import { ownDecks, seatPairs, startGame, type ApiError } from "../lobby/api";
import { useRestored } from "../lobby/hooks";
import { leaveMatch, rematch, rememberMatch } from "../lobby/matches";
import { chosenPair, FORM_KEY } from "../lobby/model";
import { usePractice } from "../lobby/hooks";
import { Modal, Sure } from "../lobby/parts";
import { lobby } from "../logic/lobby";
import { replayPath } from "../match/route";
import { Nav } from "../nav/Nav";
import { pastGameSetup, reviewOf } from "./api";
import { useBox } from "./hooks";
import { deckNamer, matchRows, plural, when, type Filters, type MatchRow, type PastGame } from "./model";
import type { PastGames } from "./hooks";
import "../lobby/lobby.css";
import "./history.css";
import { Markdown } from "../prose/Markdown";

/** The navigation around a page: a bottom bar on an upright phone, else on top. */
export function Frame({ screen, children }: { screen: "history" | "past"; children: ReactNode }) {
  const { width, height } = useBox();
  const wide = width >= 700 && height >= 500;
  const phone = Math.min(width, height) < 500;
  const bottom = !wide && height > width;
  const nav = <Nav current="history" wide={wide} />;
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

/** The lobby's own buddy setting, for a game that did not record one. */
function lobbyBuddy() {
  try {
    return !!(JSON.parse(localStorage.getItem(FORM_KEY) ?? "null") as { buddy?: boolean } | null)?.buddy;
  } catch {
    return false;
  }
}

/** A new game as a past single one was, started at once by the lobby's own Start. */
async function gameAgain(game: PastGame, asked: Asked) {
  const setup = await pastGameSetup(game.game_id);
  if (setup.closed) throw new Error(setup.closed);
  const { decklist, opponent_decklist: theirs } = setup;
  if (!decklist || !theirs) throw new Error("The lists of this game are not stored, so it can not be played again.");
  if (!setup.opponent_ai) throw new Error("This game was not against the AI, so it can not be started again here.");
  const [{ pairs, practice }, own] = await Promise.all([seatPairs(), ownDecks().catch(() => null)]);
  // a kept deck with the list that was played keeps its name and record
  const seat = (name: string, fingerprint: string | null, text: string) => {
    const kept = fingerprint ? own?.find((d) => d.valid && d.fingerprint === fingerprint) : undefined;
    return kept ? { name, deckId: kept.id } : { name, text };
  };
  const last = game.ai_model && game.ai_effort ? { model: game.ai_model, effort: game.ai_effort } : undefined;
  const lost = await lostGame(setup.player, [setup.player, setup.opponent], asked);
  if (lost) {
    rememberSeat(localStorage, { gameId: lost.game_id, uid: lost.seats[setup.player], aiUid: lost.seats[setup.opponent] ?? null });
    return location.assign(gameAddress(lost.game_id));
  }
  const id = await startGame(localStorage, {
    me: seat(setup.player, game.deck.deck, decklist),
    opp: seat(setup.opponent, game.opponent_deck.deck, theirs),
    buddy: setup.buddy ?? lobbyBuddy(),
    seed: "",
    pair: practice ? undefined : chosenPair(pairs, last),
  });
  location.assign(`/${id}/`);
}

/** A new match as the old one was, started at once. */
async function matchAgain(matchId: string) {
  const made = await rematch(matchId);
  rememberSeat(localStorage, { gameId: made.game_id!, uid: made.seat_uid!, aiUid: null });
  rememberMatch(localStorage, made.game_id!, made.match_id);
  location.assign(gameAddress(made.game_id!));
}

function ReviewText({ game }: { game: PastGame }) {
  const [said, setSaid] = useState<string | null>(null);
  useEffect(() => {
    reviewOf(game).then(
      (r) => setSaid(r.text ?? (r.failed ? "No review of this game could be written." : "There is no review of this game.")),
      (e: Error) => setSaid(`Could not load the review: ${e.message}`),
    );
  }, [game]);
  return said === null ? <p className="hi-mute">Loading...</p> : <Markdown className="hi-review" text={said} />;
}

/** Looking back at a row's games: nothing here starts anything. */
function Look({ row }: { row: MatchRow }) {
  const [open, setOpen] = useState(false);
  const several = row.games.length > 1;
  const number = (game: PastGame, i: number) => game.game_number ?? i + 1;
  const close = () => setOpen(false);
  return (
    <>
      {row.match?.status !== "running" && (
        <span className="hi-replays">
          {several && <span className="hi-mute hi-small">Replay</span>}
          {row.games.map((game, i) => (
            <a
              key={game.game_id}
              className="hi-button"
              href={replayPath(game.game_id)}
              aria-label={several ? `Replay game ${number(game, i)}` : undefined}
            >
              {several ? number(game, i) : "Replay"}
            </a>
          ))}
        </span>
      )}
      <button type="button" onClick={() => setOpen(true)}>
        Review
      </button>
      {open && (
        <Modal label="Review" onClose={close}>
          <div className="lb-sheet">
            <div className="lb-row lb-sheet-head">
              <b className="lb-grow">Review</b>
              <button type="button" onClick={close}>
                Close
              </button>
            </div>
            <div className="lb-sheet-body lb-scroll hi-col">
              {row.games.map((game, i) => (
                <section key={game.game_id}>
                  {several && <h3>Game {number(game, i)}</h3>}
                  <ReviewText game={game} />
                </section>
              ))}
            </div>
          </div>
        </Modal>
      )}
    </>
  );
}

function Actions({ row, onChanged }: { row: MatchRow; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  useRestored(() => setBusy(false));
  const asked = useRef<Set<string> | null>(null);
  const game = row.games[row.games.length - 1];
  const run = (what: () => Promise<unknown>) => {
    setBusy(true);
    setMessage("");
    const late = new Promise<never>((_, fail) => setTimeout(() => fail(new Error("No answer. Try again.")), SEND_MS));
    Promise.race([what(), late]).catch((e: ApiError) => {
      const detail = e.detail as { reason?: string } | undefined;
      const said = e.message.startsWith("decklist(s) failed validation") ? "A deck of this game can no longer be used." : e.message;
      setMessage(detail?.reason ? lobby.waitPopupModel(e.detail as never, true).text : said);
      setBusy(false);
    });
  };
  return (
    <div className="hi-actions">
      <Look row={row} />
      <span className="hi-start">
        {row.match?.status === "running" ? (
          <Sure
            label="Leave match"
            sure="Leave it?"
            onSure={() => run(() => leaveMatch(game.match_id!).then(() => (setBusy(false), onChanged())))}
          />
        ) : busy ? (
          <button type="button" disabled>
            Starting...
          </button>
        ) : (
          <Sure label="Rematch" sure="Start it?" onSure={() => run(() => (row.match ? matchAgain(game.match_id!) : gameAgain(game, asked)))} />
        )}
      </span>
      {message && (
        <p className="hi-note" role="alert">
          {message}
        </p>
      )}
    </div>
  );
}

function Row({ row, mine, theirs, onChanged, practice }: { row: MatchRow; mine: Namer; theirs: Namer; onChanged: () => void; practice: boolean }) {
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
            row.match ? `best of ${row.match.best_of === 3 ? "three" : row.match.best_of}` : "",
            row.games.length > 1
              ? `${plural(row.games.length, "game")}, turns ${turns}`
              : last.turns
                ? plural(last.turns, "turn")
                : "no turns played",
            // a row of one game of a match, as a result filter leaves it
            row.match && !row.score && last.game_number
              ? `game ${last.game_number} of the match (${row.match.status} ${row.match.wins}-${row.match.losses})`
              : "",
            row.games.length > 1 && abandoned ? `${abandoned} abandoned` : "",
            when(last.finished_at),
            `against ${last.opponent}`,
            last.ai_model && !practice ? `${last.ai_model} ${last.ai_effort ?? ""}`.trim() : "",
          ]
            .filter(Boolean)
            .join(", ")}
        </div>
      </div>
      <Actions row={row} onChanged={onChanged} />
    </li>
  );
}

/** The loaded past matches, with the rest on demand. */
export function MatchList({ past, filters }: { past: PastGames; filters: Filters }) {
  const practice = usePractice();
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
          <Row key={row.key} row={row} mine={mine} theirs={theirs} onChanged={past.reload} practice={practice} />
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
