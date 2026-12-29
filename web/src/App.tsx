import { DebugGame } from "./debug/DebugGame";
import { DebugLobby } from "./debug/DebugLobby";
import { lobby } from "./logic/lobby";
import { GamePage } from "./play/GamePage";
import { ReplayPage } from "./replay/ReplayPage";
import { gameIdFromPath, isReplayPath } from "./route";

export function App({ path, search, buildId }: { path: string; search: string; buildId: string }) {
  const gameId = gameIdFromPath(path);
  // the text page stays for tests, at the game's own address with `?debug`
  const debug = new URLSearchParams(search).has("debug");
  if (gameId && isReplayPath(path)) return <ReplayPage gameId={gameId} />;
  if (gameId && !debug) return <GamePage gameId={gameId} />;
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
