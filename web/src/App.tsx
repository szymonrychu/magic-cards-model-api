import { DebugGame } from "./debug/DebugGame";
import { DebugLobby } from "./debug/DebugLobby";
import PastPages from "./history/PastPages";
import { Lobby } from "./lobby/Lobby";
import { lobby } from "./logic/lobby";
import { gameIdFromPath, pastPageFromSearch } from "./route";

export function App({ path, buildId }: { path: string; buildId: string }) {
  const gameId = gameIdFromPath(path);
  const past = gameId ? null : pastPageFromSearch(location.search);
  if (past) return <PastPages page={past} />;
  // `?debug` keeps the plain page that starts a game against the practice opponent
  if (!gameId && !new URLSearchParams(location.search).has("debug")) return <Lobby buildId={buildId} />;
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
