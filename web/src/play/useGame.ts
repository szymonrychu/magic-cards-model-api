import { useEffect, useState } from "react";
import { eventSource } from "../events/stream";
import { createController, type Controller, type ControllerOptions } from "../game/controller";
import { localRules } from "../game/rules";
import { resolveSeat } from "../game/seats";
import { mirrorWaiting } from "../game/waiting";

/** The controller of one game, started and mirrored on the page's body. */
export function useGame(gameId: string, extra: Partial<ControllerOptions> = {}): Controller | null {
  const [controller, setController] = useState<Controller | null>(null);

  useEffect(() => {
    let live: Controller | null = null;
    let unmirror = () => {};
    let gone = false;
    void resolveSeat(localStorage, gameId).then((seat) => {
      if (gone) return;
      live = createController({
        gameId,
        uid: seat.uid,
        aiUid: seat.aiUid,
        rules: localRules(localStorage),
        source: eventSource(gameId, seat.uid),
        finger: () => matchMedia("(pointer: coarse)").matches,
        ...extra,
      });
      unmirror = mirrorWaiting(live, document.body);
      live.start();
      setController(live);
    });
    return () => {
      gone = true;
      unmirror();
      live?.stop();
    };
    // `extra` is read once: its functions look up the current value themselves.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [gameId]);

  return controller;
}
