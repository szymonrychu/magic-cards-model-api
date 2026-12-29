import { useSyncExternalStore } from "react";
import { Board } from "../board/Board";
import type { GameView } from "../cards/types";
import type { Controller } from "../game/controller";
import { defaultSlots, type GameSlots } from "./slots";
import { useGame } from "./useGame";
import "./play.css";

export function GamePage({ gameId, slots = defaultSlots }: { gameId: string; slots?: GameSlots }) {
  const controller = useGame(gameId);
  return controller ? <Table controller={controller} slots={slots} /> : <p>Opening...</p>;
}

function Table({ controller, slots }: { controller: Controller; slots: GameSlots }) {
  const state = useSyncExternalStore(controller.subscribe, controller.getState);
  const board = controller.board();
  if (!board) return <p data-testid="connection">{state.connection}</p>;
  const props = { controller, board, state };
  return (
    <div className="game-page">
      <Board
        view={board as unknown as GameView}
        mainButton={{ label: "Pass" }}
        onMain={() => controller.pass()}
        onCard={(id) => controller.tapCard(id, { direct: true })}
        onPhase={slots.phase(props)}
        slots={{ stack: slots.stack(props), buddy: slots.buddy(props), log: slots.log(props), menu: slots.menu(props) }}
      />
      {slots.arrows(props)}
      <div className="dock">{slots.questions(props)}</div>
    </div>
  );
}
