// The named places of the game page that other parts plug into. Each gets the
// controller and the page's state; replace a default to plug in.
import type { ReactNode } from "react";
import type { Board } from "../api/types";
import type { Controller } from "../game/controller";
import type { State } from "../game/store";
import { Ask, Pregame, Question } from "./PlainQuestions";

export interface SlotProps {
  controller: Controller;
  board: Board;
  state: State;
}

export type GameSlots = {
  /** Answers to what the engine asks (F6). */
  questions: (props: SlotProps) => ReactNode;
  /** Graveyard, exile and the other card viewers (F6). */
  viewers: (props: SlotProps & { open: { username: string; zone: string } | null; close(): void }) => ReactNode;
  /** The stack panel, and the arrows over the board (F5). */
  stack: (props: SlotProps) => ReactNode;
  arrows: (props: SlotProps) => ReactNode;
  /** What a tap on the phase strip does (F7). */
  phase: (props: SlotProps) => ((step: string) => void) | undefined;
  /** Buddy, log and game menu (F8). */
  buddy: (props: SlotProps) => ReactNode;
  log: (props: SlotProps) => ReactNode;
  menu: (props: SlotProps) => ReactNode;
};

function PlainQuestions({ controller, board, state }: SlotProps) {
  const view = controller.asked();
  const question = controller.question();
  if (state.ask) return <Ask key={state.ask.cardId} controller={controller} ask={state.ask} />;
  if (board.pregame) return <Pregame controller={controller} state={state} />;
  return view && question ? <Question controller={controller} view={view} state={state} /> : null;
}

function PlainStack({ controller, board }: SlotProps) {
  if (!board.stack.length) return null;
  return (
    <ol className="plain-stack" data-testid="stack-row" aria-label="Stack, newest first">
      {[...board.stack].reverse().map((object) => (
        <li key={object.id}>
          <button type="button" data-card-id={object.id} onClick={() => controller.tapTarget(object.id!)}>
            {object.name}
          </button>
        </li>
      ))}
    </ol>
  );
}

export const defaultSlots: GameSlots = {
  // called, not mounted: nothing asked is nothing drawn
  questions: PlainQuestions,
  viewers: () => null,
  stack: (props) => (props.board.stack.length ? <PlainStack {...props} /> : null),
  arrows: () => null,
  phase: () => undefined,
  buddy: () => null,
  log: () => null,
  menu: () => null,
};
