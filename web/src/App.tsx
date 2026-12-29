import { DebugGame } from "./debug/DebugGame";
import { DebugLobby } from "./debug/DebugLobby";
import PastPages from "./history/PastPages";
import { Lobby } from "./lobby/Lobby";
import { lobby } from "./logic/lobby";
import { MatchPage } from "./match/MatchPage";
import { matchGameFromPath } from "./match/route";
import { gameIdFromPath, pastPageFromPath } from "./route";

export function App({ path, buildId }: { path: string; buildId: string }) {
  const matchGame = matchGameFromPath(path);
  if (matchGame) return <MatchPage gameId={matchGame} />;
  const gameId = gameIdFromPath(path);
  const past = gameId ? null : pastPageFromPath(path);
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
