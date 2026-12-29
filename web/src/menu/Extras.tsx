/** Everything of this part that lies over the page rather than in the board. */
import type { Board } from "../api/types";
import type { Controller } from "../game/controller";
import type { State } from "../game/store";
import { Buddy } from "../buddy/Buddy";
import { GameOver, Review } from "../gameover/GameOver";
import { NamePreview } from "../log/NamePreview";
import { logLines } from "../log/lines";
import { SinceLeft } from "../log/SinceLeft";
import type { Settings } from "../passing/settings";
import { useWakeLock } from "../status/useWakeLock";
import { withOtherZones } from "../status/zones";
import { Dialogs } from "./Dialogs";
import { uiOf, type Ui } from "./ui";

export function Extras({ controller, board, state, settings, ui }: { controller: Controller; board: Board; state: State; settings: Settings; ui: Ui }) {
  const over = !!board.winner || board.drawn;
  useWakeLock(!over);
  const hand = board.hands[board.you ?? ""] ?? [];
  const elsewhere = (withOtherZones(board).hands[board.you ?? ""] ?? []).slice(hand.length);
  const show = (card: string) => uiOf(controller).set({ card });
  return (
    <>
      {elsewhere.length > 0 && <style>{`${elsewhere.map((c) => `.game-page .hand [data-card-id="${c.id}"]`).join(",")}{outline:2px dashed #c9a7ff;outline-offset:-3px}`}</style>}
      {/* an open log is not spoken over */}
      {!ui.log && <Buddy controller={controller} state={state} settings={settings} />}
      {!over && board.you && (
        <SinceLeft gameId={board.game_id} lines={logLines(state.log.entries, board.you)} lastSeq={state.log.lastSeq} show={show} openLog={() => uiOf(controller).set({ log: true })} />
      )}
      {over && <GameOver controller={controller} board={board} />}
      <Dialogs controller={controller} state={state} ui={ui} review={<Review controller={controller} state={state} />} />
      {ui.card && <NamePreview name={ui.card} close={() => uiOf(controller).set({ card: null })} />}
    </>
  );
}
