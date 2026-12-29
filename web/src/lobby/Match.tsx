import { useEffect, useState } from "react";
import type { Places } from "../api/schema.gen";
import { lobby } from "../logic/lobby";
import { places as askPlaces, seatPairs, startGame, type ApiError } from "./api";
import { useCheck, useDeckText, useOnline, useRestored, type DeckText } from "./hooks";
import type { DeckEntry, Side } from "./model";
import { Checks, Pips } from "./parts";

export type Form = { name: string; opponent: string; seed: string; buddy: boolean; bo3: boolean };

/** How often the lobby asks whether a place is free. */
const PLACES_POLL_MS = 15000;

const AI_MODELS = ["Opus", "Sonnet"];
const EFFORTS = ["high", "medium", "low"];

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
  const [pairs, setPairs] = useState<{ model: string; effort: string }[]>([]);
  const [withoutBuddy, setWithoutBuddy] = useState(false);
  const [error, setError] = useState("");
  const [starting, setStarting] = useState(false);
  const [visit, setVisit] = useState(0);
  const buddy = form.buddy && !withoutBuddy;
  useRestored(() => {
    setStarting(false);
    setError("");
    setVisit((n) => n + 1);
  });

  useEffect(() => {
    seatPairs().then(
      (r) => setPairs(r.pairs),
      () => setPairs([]),
    );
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
        : (mine?.error ?? theirs?.error ?? "");
  const ready = !!(mine?.text.trim() && theirs?.text.trim()) && !blocked && !full && !starting;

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
      pairs,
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
      <h3>Opponent AI: model and effort</h3>
      <div className="lb-ai">
        {AI_MODELS.map((model) => (
          <div key={model}>
            <span className="lb-small">{model}</span>
            {EFFORTS.map((effort) => (
              <button
                key={effort}
                type="button"
                disabled
                aria-label={`${model} ${effort}`}
                aria-pressed={model === "Sonnet" && effort === "high"}
              >
                {effort}
              </button>
            ))}
          </div>
        ))}
      </div>
      <p className="lb-mute lb-small">Fixed to Sonnet high for now.</p>
      <div className="lb-two">
        {field("name", "Your name", "you")}
        {field("opponent", "Opponent name", "claude")}
      </div>
      {field("seed", "Seed (optional)", "random")}
    </div>
  );
}
