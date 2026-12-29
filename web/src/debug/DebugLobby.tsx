// Plain page for tests and debugging: start a game against the practice
// opponent. Neither seat is an AI seat, so the server starts none;
// scripts/play/lan.py plays the seat it knows by name.
import { useEffect, useState } from "react";
import { rememberSeat, gameAddress } from "../game/seats";
import { config, http } from "../logic/api";
import { lobby } from "../logic/lobby";

type Created = { game_id: string; seat_uids: Record<string, string> };

// The same name as PRACTICE in scripts/play/lan.py.
const PRACTICE = "practice-opponent";

async function newGame(mine: string, theirs: string) {
  const list = async (name: string) =>
    (await http.api<{ text: string }>("GET", `${config.apiBase()}/decks/${encodeURIComponent(name)}`)).text;
  const players = [
    lobby.seatEntry({ username: "you", decklistText: await list(mine), ai: false }),
    lobby.seatEntry({ username: PRACTICE, decklistText: await list(theirs), ai: false }),
  ];
  const created = await http.api<Created>("POST", `${config.lobbyBase()}/games`, { players });
  rememberSeat(localStorage, {
    gameId: created.game_id,
    uid: created.seat_uids.you,
    aiUid: created.seat_uids[PRACTICE],
  });
  location.href = gameAddress(created.game_id);
}

export function DebugLobby() {
  const [decks, setDecks] = useState<string[]>([]);
  const [picked, setPicked] = useState<[string, string]>(["boros_energy.txt", "dimir_control.txt"]);
  const [error, setError] = useState("");

  useEffect(() => {
    http
      .api<{ decks: Array<string | { name: string }> }>("GET", `${config.apiBase()}/decks`)
      .then((r) => setDecks(r.decks.map((d) => (typeof d === "string" ? d : d.name))))
      .catch((e: Error) => setError(e.message));
  }, []);

  return (
    <section>
      {picked.map((value, seat) => (
        <label key={seat}>
          {seat ? "Opponent's deck " : "Your deck "}
          <select
            value={value}
            onChange={(e) => setPicked(seat ? [picked[0], e.target.value] : [e.target.value, picked[1]])}
          >
            {decks.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </label>
      ))}
      <button data-testid="new-game" onClick={() => newGame(...picked).catch((e: Error) => setError(e.message))}>
        New practice game
      </button>
      <p>{error}</p>
      <ul>
        {lobby.loadSavedGames(localStorage).map((game) => (
          <li key={game.gameId}>
            <a href={gameAddress(game.gameId)}>{lobby.shortGameId(game.gameId)}</a>
          </li>
        ))}
      </ul>
    </section>
  );
}
