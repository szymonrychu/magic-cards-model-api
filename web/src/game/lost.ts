/** A new game whose answer got lost is found again in the list, not made twice. */
import { useRef } from "react";
import { useRestored } from "../lobby/hooks";
import { config, http } from "../logic/api";

type Listed = { game_id: string; players: string[]; is_over: boolean; seats: Record<string, string> };
/** The games there were before the first ask. */
export type Asked = { current: Set<string> | null };

/** One try at a time: a press while one is still on its way gets that same try. */
export function useAgain() {
  const asked = useRef<Set<string> | null>(null);
  const running = useRef<Promise<unknown> | null>(null);
  // the list is only for a lost answer: not after a refusal, nor for a page come back
  useRestored(() => (asked.current = null));
  return (what: (asked: Asked) => Promise<unknown>) =>
    (running.current ??= what(asked)
      .catch((e: { status?: number }) => {
        // a 5xx may come from the gateway after the game was made: a lost answer
        if (e.status && e.status < 500) asked.current = null;
        throw e;
      })
      .finally(() => (running.current = null)));
}

export async function lostGame(me: string, players: string[], asked: Asked): Promise<Listed | undefined> {
  const { games = [] } = await http.api<{ games?: Listed[] }>("GET", `${config.lobbyBase()}/games`);
  const lost = asked.current && games.find((g) => !asked.current!.has(g.game_id) && !g.is_over && g.seats[me] && players.every((p) => g.players.includes(p)));
  asked.current ??= new Set(games.map((g) => g.game_id));
  return lost || undefined;
}
