import { useEffect, useState } from "react";
import type { Places, SeatPairsResponse } from "../api/schema.gen";
import { lobby } from "../logic/lobby";
import { places as askPlaces, seatPairs, startGame, type ApiError } from "./api";
import { useCheck, useDeckText, useOnline, useRestored, type DeckText } from "./hooks";
import { CHOICES, chosenPair, listedPair, type DeckEntry, type Pair, type Side } from "./model";
import { Checks, Pips } from "./parts";

export type Form = { name: string; opponent: string; seed: string; buddy: boolean; bo3: boolean; pair?: Pair };

/** How often the lobby asks whether a place is free. */
const PLACES_POLL_MS = 15000;
const PAIRS_RETRY_MS = 3000;
/** A read that has not answered by now counts as failed: a phone may let it hang. */
const PAIRS_READ_MS = 10_000;

export type Match = ReturnType<typeof useMatch>;

/** Everything Start needs: the two lists, their checks, the free places. */
export function useMatch(
  me: DeckEntry | undefined,
  opp: DeckEntry | undefined,
  /** Why a picked deck is not there, and how to ask for it again. */
  waiting: string,
  retry: (() => void) | undefined,
  local: Record<string, string>,
  form: Form,
  version: number,
  shown: boolean,
) {
  const mine = useDeckText(me?.ref, local, version);
  const theirs = useDeckText(opp?.ref, local, version);
  const myCheck = useCheck(mine?.text);
  const theirCheck = useCheck(theirs?.text);
  const online = useOnline();
  const [places, setPlaces] = useState<{ buddy: boolean; answer: Places } | null>(null);
  const [listed, setListed] = useState<SeatPairsResponse | null>(null);
  const [unread, setUnread] = useState(false);
  const pairs = listed?.pairs ?? [];
  const practice = !!listed?.practice;
  const [withoutBuddy, setWithoutBuddy] = useState(false);
  const [error, setError] = useState("");
  const [starting, setStarting] = useState(false);
  const [visit, setVisit] = useState(0);
  const buddy = form.buddy && !withoutBuddy;
  const pair = practice ? undefined : chosenPair(pairs, form.pair);
  useRestored(() => {
    setStarting(false);
    setError("");
    setVisit((n) => n + 1);
  });

  useEffect(() => {
    let stale = false;
    let timer: ReturnType<typeof setTimeout>;
    const read = () => {
      const late = new Promise<never>((_, fail) => (timer = setTimeout(fail, PAIRS_READ_MS)));
      return Promise.race([seatPairs(), late]).then(
        (answer) => {
          clearTimeout(timer);
          if (!stale) setListed(answer);
        },
        () => {
          clearTimeout(timer);
          if (stale) return;
          setUnread(true);
          timer = setTimeout(read, PAIRS_RETRY_MS);
        },
      );
    };
    void read();
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, []);

  useEffect(() => {
    if (!shown || !online) return;
    let stale = false;
    const ask = () =>
      askPlaces(buddy).then(
        (answer) => {
          if (!stale) setPlaces({ buddy, answer });
        },
        () => undefined,
      );
    void ask();
    const timer = setInterval(ask, PLACES_POLL_MS);
    return () => {
      stale = true;
      clearInterval(timer);
    };
  }, [shown, online, buddy, visit]);

  const full = places?.buddy === buddy && places.answer.reason ? places.answer : null;
  const name = form.name.trim() || "you";
  const opponent = form.opponent.trim() || "claude";
  const invalid = [myCheck, theirCheck].some((c) => c.check && !c.check.valid);
  const blocked = !online
    ? "No connection."
    : waiting
      ? waiting
    : name === opponent
      ? "The two players need different names."
      : invalid
        ? "Fix the deck first."
        : !listed && unread
          ? "The list of AI models could not be read. Trying again."
          : (mine?.error ?? theirs?.error ?? "");
  const ready = !!(mine?.text.trim() && theirs?.text.trim()) && !!listed && !blocked && !full && !starting;

  const seat = (label: string, deck: DeckText) =>
    deck.own ? { name: label, deckId: deck.own.id } : { name: label, text: deck.text };

  const start = () => {
    setStarting(true);
    setError("");
    startGame(localStorage, {
      me: seat(name, mine!),
      opp: seat(opponent, theirs!),
      buddy,
      bo3: form.bo3,
      seed: form.seed,
      pair,
    }).then(
      (id) => location.assign(`/${id}/`),
      (e: ApiError) => {
        const detail = e.detail as Places | undefined;
        if (e.status === 409 && detail?.reason) setPlaces({ buddy, answer: detail });
        else setError(e.message.startsWith("decklist(s) failed validation") ? "Fix the deck first." : e.message);
        setStarting(false);
      },
    );
  };

  return {
    checks: { me: myCheck, opp: theirCheck },
    pairs,
    pair,
    practice,
    listed: !!listed,
    full,
    blocked,
    error,
    ready,
    starting,
    retry,
    start,
    withoutBuddy: form.buddy && withoutBuddy,
    startWithoutBuddy: () => setWithoutBuddy(true),
    rearmBuddy: () => setWithoutBuddy(false),
  };
}

export function PlacesNote({ match }: { match: Match }) {
  if (!match.full) return null;
  const view = lobby.waitPopupModel(match.full, true);
  return (
    <div className="lb-note lb-err" role="status" data-testid="places-full">
      <p>
        <b>{view.text}</b> {view.detail}
      </p>
      {match.full.reason === "no_buddy" && (
        <button type="button" onClick={match.startWithoutBuddy}>
          Play without a buddy
        </button>
      )}
    </div>
  );
}

export function StartBar({ match }: { match: Match }) {
  const reason = match.error || match.blocked;
  return (
    <div className="lb-start">
      {reason && (
        <p className="lb-note lb-err" role="alert">
          {reason}
        </p>
      )}
      {match.retry && (
        <button type="button" onClick={match.retry}>
          Try again
        </button>
      )}
      <button type="button" className="lb-go" data-testid="start-game" disabled={!match.ready} onClick={match.start}>
        {match.full ? "No AI place free" : match.starting ? "Starting..." : "Start game"}
      </button>
    </div>
  );
}

export function MatchFields({
  match,
  decks,
  unsaved,
  form,
  onForm,
  onChoose,
  fold,
}: {
  match: Match;
  decks: Record<Side, DeckEntry | undefined>;
  unsaved: string[];
  form: Form;
  onForm: (form: Form) => void;
  onChoose: (side: Side) => void;
  fold: boolean;
}) {
  const field = (key: "name" | "opponent" | "seed", label: string, placeholder: string) => (
    <label className="lb-field">
      <span className="lb-mute lb-small">{label}</span>
      <input
        value={form[key]}
        placeholder={placeholder}
        inputMode={key === "seed" ? "numeric" : undefined}
        onChange={(e) => onForm({ ...form, [key]: e.target.value })}
      />
    </label>
  );
  return (
    <div className="lb-match">
      <PlacesNote match={match} />
      <div className="lb-versus">
        {(["me", "opp"] as const).map((side) => {
          const deck = decks[side];
          const check = match.checks[side];
          return (
            <div key={side} className="lb-side">
              <button type="button" className="lb-deckrow" data-testid={`choose-${side}`} onClick={() => onChoose(side)}>
                {deck && <Pips colors={deck.colors} />}
                <span className="lb-cut">
                  <span className="lb-mute lb-small">{side === "me" ? "You" : "Against"}</span> <b>{deck?.name ?? "..."}</b>
                </span>
              </button>
              {check.check && (!check.check.valid || (check.check.support_warnings?.length ?? 0) > 0) && (
                <Checks check={check.check} fold={fold || check.check.valid} />
              )}
              {check.error && <p className="lb-note lb-err">{check.error}</p>}
              {deck && unsaved.includes(deck.ref) && (
                <p className="lb-note lb-warn">The saved list is played: your changes are not saved.</p>
              )}
            </div>
          );
        })}
      </div>
      <div className="lb-switches">
        <button
          type="button"
          role="switch"
          aria-checked={form.bo3}
          className="lb-switch"
          data-testid="best-of-three"
          onClick={() => onForm({ ...form, bo3: !form.bo3 })}
        >
          <span aria-hidden="true" />
          Best of three
        </button>
        <button
          type="button"
          role="switch"
          aria-checked={form.buddy && !match.withoutBuddy}
          className="lb-switch"
          onClick={() => {
            match.rearmBuddy();
            if (!match.withoutBuddy) onForm({ ...form, buddy: !form.buddy });
          }}
        >
          <span aria-hidden="true" />
          AI buddy proposes plays{match.withoutBuddy && ", not in this game"}
        </button>
      </div>
      <AiPicker match={match} onPick={(pair) => onForm({ ...form, pair })} />
      <div className="lb-two">
        {field("name", "Your name", "you")}
        {field("opponent", "Opponent name", "claude")}
      </div>
      {field("seed", "Seed (optional)", "random")}
    </div>
  );
}

/** How hard the opponent thinks, of what the server can start. */
function AiPicker({ match, onPick }: { match: Match; onPick: (pair: Pair) => void }) {
  const { pairs, pair, practice } = match;
  const offered = practice ? [] : pairs;
  const all = CHOICES.every(({ effort }) => listedPair(offered, effort));
  const why = !match.listed
    ? "Looking for your opponent..."
    : practice
      ? "There is no AI here: you play a simple practice opponent that follows a script."
      : all
        ? ""
        : "Greyed choices are not set up on this server.";
  return (
    <fieldset className="lb-ai" aria-describedby={why ? "lb-ai-why" : undefined}>
      <legend>How hard your opponent thinks</legend>
      {!practice && <p className="lb-mute lb-small">The harder it thinks, the more of the AI budget a game uses.</p>}
      {CHOICES.map(({ effort, name, about }) => {
        const found = listedPair(offered, effort);
        return (
          <label key={effort} title={found ? undefined : why}>
            <input type="radio" name="ai-pair" disabled={!found} checked={!!found && found === pair} onChange={() => onPick(found!)} />
            <span>
              <b>{name}</b> <span className="lb-small">{about}</span>
            </span>
          </label>
        );
      })}
      {why && (
        <p id="lb-ai-why" className="lb-mute lb-small">
          {why}
        </p>
      )}
    </fieldset>
  );
}
