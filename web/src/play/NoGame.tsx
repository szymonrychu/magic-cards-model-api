// What the game page says when no board has ever come.
import { useEffect, useState } from "react";
import { resolveSeat } from "../game/seats";
import { config, http } from "../logic/api";
import { replayPath } from "../match/route";
import { DeadEnd } from "../nav/DeadEnd";

/** Whether the record of a game that is gone can still be replayed. */
function useRecord(gameId: string, gone: boolean) {
  const [record, setRecord] = useState(false);
  useEffect(() => {
    if (!gone) return;
    let stale = false;
    void resolveSeat(localStorage, gameId).then(({ uid }) => {
      const path = `${config.apiBase()}/games/${gameId}/review?boards=false`;
      return http.api("GET", uid ? http.withUid(path, uid) : path).then(
        () => !stale && setRecord(true),
        () => {},
      );
    });
    return () => {
      stale = true;
    };
  }, [gameId, gone]);
  return record;
}

export function NoGame({ gameId, connection }: { gameId: string; connection: string }) {
  const gone = connection === "error: HTTP 404";
  const record = useRecord(gameId, gone);
  if (connection === "ok" || connection === "idle") return <DeadEnd text="Opening the game..." />;
  if (!gone) return <DeadEnd text="The game could not be loaded." retry />;
  return (
    <DeadEnd text="This game is over or no longer there.">
      {record && <a href={replayPath(gameId)}>Watch the replay</a>}
    </DeadEnd>
  );
}
