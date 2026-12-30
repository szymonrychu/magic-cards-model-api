/** A new game whose answer got lost is found again in the list, not made twice. */
import { config, http } from "../logic/api";

type Listed = { game_id: string; players: string[]; is_over: boolean; seats: Record<string, string> };
/** The games there were before the first ask. */
export type Asked = { current: Set<string> | null };

export async function lostGame(me: string, players: string[], asked: Asked): Promise<Listed | undefined> {
  const { games = [] } = await http.api<{ games?: Listed[] }>("GET", `${config.lobbyBase()}/games`);
  const lost = asked.current && games.find((g) => !asked.current!.has(g.game_id) && !g.is_over && g.seats[me] && players.every((p) => g.players.includes(p)));
  asked.current ??= new Set(games.map((g) => g.game_id));
  return lost || undefined;
}
