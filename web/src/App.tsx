import { DebugGame } from "./debug/DebugGame";
import { DebugLobby } from "./debug/DebugLobby";
import PastPages from "./history/PastPages";
import { lobby } from "./logic/lobby";
import { gameIdFromPath, pastPageFromSearch } from "./route";

export function App({ path, buildId }: { path: string; buildId: string }) {
  const gameId = gameIdFromPath(path);
  const past = gameId ? null : pastPageFromSearch(location.search);
  if (past) return <PastPages page={past} />;
  return (
    <main>
      {gameId ? (
        <>
          <h1>Game {lobby.shortGameId(gameId)}</h1>
          <p data-testid="game-id">{gameId}</p>
          <DebugGame gameId={gameId} />
        </>
      ) : (
        <>
          <h1>Lobby</h1>
          <DebugLobby />
        </>
      )}
      <footer>build {buildId}</footer>
    </main>
  );
}
