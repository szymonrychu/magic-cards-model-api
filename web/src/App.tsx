import { shortGameId } from "../../ui/lobby_model.js";
import { gameIdFromPath } from "./route";

export function App({ path, buildId }: { path: string; buildId: string }) {
  const gameId = gameIdFromPath(path);
  return (
    <main>
      {gameId ? (
        <>
          <h1>Game {shortGameId(gameId)}</h1>
          <p data-testid="game-id">{gameId}</p>
        </>
      ) : (
        <h1>Lobby</h1>
      )}
      <footer>build {buildId}</footer>
    </main>
  );
}
