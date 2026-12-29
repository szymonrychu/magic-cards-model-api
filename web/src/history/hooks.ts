import { useCallback, useEffect, useRef, useState } from "react";
import { useRestored } from "../lobby/hooks";
import type { GameRow } from "../lobby/model";
import { liveGames, pastGames } from "./api";
import type { Deck, Filters, PastGame } from "./model";

export function useBox() {
  const read = () => ({ width: window.innerWidth, height: window.innerHeight });
  const [box, setBox] = useState(read);
  useEffect(() => {
    const update = () => setBox(read());
    window.addEventListener("resize", update);
    return () => window.removeEventListener("resize", update);
  }, []);
  return box;
}

export type Loaded = {
  results: PastGame[];
  total: number;
  decks: Deck[];
  opponentDecks: Deck[];
};

/** Kept per login only: the server answers 404 without one. */
export const signedOut = (error: Error & { status?: number }) => error.status === 404;

export function usePastGames(filters: Filters) {
  const [data, setData] = useState<(Loaded & { filters: Filters }) | null>(null);
  const [error, setError] = useState("");
  const [anonymous, setAnonymous] = useState(false);
  const [busy, setBusy] = useState(false);
  const asked = useRef(filters);

  const load = useCallback(
    (offset: number) => {
      pastGames(filters, offset).then(
        (page) => {
          if (asked.current !== filters) return;
          setBusy(false);
          setError("");
          setData((old) => {
            const before = offset && old ? old.results : [];
            const known = new Set(before.map((g) => g.game_id));
            return {
              filters,
              results: [...before, ...page.results.filter((g) => !known.has(g.game_id))],
              total: page.total,
              decks: page.decks,
              opponentDecks: page.opponent_decks,
            };
          });
        },
        (e: Error & { status?: number }) => {
          if (asked.current !== filters) return;
          setBusy(false);
          if (signedOut(e)) setAnonymous(true);
          else setError(`Could not load the past matches: ${e.message}`);
        },
      );
    },
    [filters],
  );
  useEffect(() => {
    asked.current = filters;
    load(0);
  }, [filters, load]);

  return {
    data,
    stale: data !== null && data.filters !== filters,
    error,
    anonymous,
    busy,
    reload: () => load(0),
    more: () => {
      if (!data) return;
      setBusy(true);
      load(data.results.length);
    },
  };
}

export type PastGames = ReturnType<typeof usePastGames>;

export function useLiveGames() {
  const [rows, setRows] = useState<GameRow[] | null>(null);
  const [error, setError] = useState("");
  const [visit, setVisit] = useState(0);
  useRestored(() => setVisit((n) => n + 1));
  useEffect(() => {
    const refresh = () => {
      if (document.hidden) return;
      liveGames(localStorage).then(
        (found) => {
          setRows(found);
          setError("");
        },
        (e: Error) => setError(`Could not load the live games: ${e.message}`),
      );
    };
    refresh();
    document.addEventListener("visibilitychange", refresh);
    return () => document.removeEventListener("visibilitychange", refresh);
  }, [visit]);
  return { rows, error, refresh: () => setVisit((n) => n + 1) };
}
