import { useEffect, useState } from "react";
import { About } from "./about/About";
import { DebugGame } from "./debug/DebugGame";
import { DebugLobby } from "./debug/DebugLobby";
import PastPages from "./history/PastPages";
import { Lobby } from "./lobby/Lobby";
import { lobby } from "./logic/lobby";
import { MatchPage } from "./match/MatchPage";
import { matchGameFromPath } from "./match/route";
import { GamePage } from "./play/GamePage";
import { ReplayPage } from "./replay/ReplayPage";
import { gameIdFromPath, isReplayPath, pastPageFromPath } from "./route";
import { NewVersion } from "./version/NewVersion";

function useHash() {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const update = () => setHash(location.hash);
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  return hash;
}

export function App({ path, search, buildId }: { path: string; search: string; buildId: string }) {
  const hash = useHash();
  const newVersion = <NewVersion buildId={buildId} />;
  const matchGame = matchGameFromPath(path);
  if (matchGame)
    return (
      <>
        {newVersion}
        <MatchPage gameId={matchGame} />
      </>
    );
  const gameId = gameIdFromPath(path);
  // the text page stays for tests, at the game's own address with `?debug`
  const debug = new URLSearchParams(search).has("debug");
  if (gameId && isReplayPath(path))
    return (
      <>
        {newVersion}
        <ReplayPage gameId={gameId} />
      </>
    );
  if (gameId && !debug)
    return (
      <>
        {newVersion}
        <GamePage gameId={gameId} />
      </>
    );
  const past = gameId ? null : pastPageFromPath(path);
  if (past)
    return (
      <>
        {newVersion}
        <PastPages page={past} />
      </>
    );
  // `?debug` keeps the plain page that starts a game against the practice opponent
  if (!gameId && !debug)
    return hash === "#about" ? (
      <About />
    ) : (
      <>
        {newVersion}
        <Lobby buildId={buildId} />
      </>
    );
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
