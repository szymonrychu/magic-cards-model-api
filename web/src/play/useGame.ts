import { useEffect, useState } from "react";
import { eventSource } from "../events/stream";
import { createController, type Controller, type ControllerOptions } from "../game/controller";
import { createServerPassing } from "../passing/server";
import { createSettings, type Settings } from "../passing/settings";
import { BUZZ, buzz } from "../passing/haptics";
import { resolveSeat } from "../game/seats";
import { mirrorWaiting } from "../game/waiting";

export type Game = { controller: Controller; settings: Settings };

/** The controller of one game, started and mirrored on the page's body. */
export function useGame(gameId: string, extra: Partial<ControllerOptions> = {}): Game | null {
  const [game, setGame] = useState<Game | null>(null);

  useEffect(() => {
    let live: Controller | null = null;
    let unmirror = () => {};
    let gone = false;
    void resolveSeat(localStorage, gameId).then((seat) => {
      if (gone) return;
      const settings = createSettings(gameId, localStorage);
      live = createController({
        gameId,
        uid: seat.uid,
        aiUid: seat.aiUid,
        rules: createServerPassing(gameId, seat.uid, settings),
        onRefused: () => settings.device().vibration && buzz(BUZZ.refused),
        source: eventSource(gameId, seat.uid),
        finger: () => matchMedia("(pointer: coarse)").matches,
        ...extra,
      });
      unmirror = mirrorWaiting(live, document.body);
      live.start();
      setGame({ controller: live, settings });
    });
    return () => {
      gone = true;
      unmirror();
      live?.stop();
    };
    // `extra` is read once: its functions look up the current value themselves.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gameId]);

  return game;
}
