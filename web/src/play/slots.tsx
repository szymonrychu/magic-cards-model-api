// The named places of the game page that other parts plug into. Each gets the
// controller and the page's state; replace a default to plug in.
import type { ReactNode } from "react";
import { ArrowLayer } from "../arrows/ArrowLayer";
import { aimOf, arrowSpecs } from "../arrows/specs";
import { MotionLayer } from "../motion/MotionLayer";
import { BigSpell } from "../stack/BigSpell";
import { StackPanel } from "../stack/StackPanel";
import type { Board } from "../api/types";
import type { Settings } from "../passing/settings";
import type { Controller } from "../game/controller";
import type { State } from "../game/store";
import { LogPanel } from "../log/LogPanel";
import { logLines } from "../log/lines";
import { MenuItems } from "../menu/Menu";
import { uiOf } from "../menu/ui";
import { StackFooterActions, StackRowActions } from "../passing/StackActions";
import { serverOf } from "../passing/server";
import { Ask, Pregame, Question } from "./PlainQuestions";

export interface SlotProps {
  controller: Controller;
  board: Board;
  state: State;
}

export interface PhaseActions {
  tap(step: string): void;
  hold(step: string): void;
  menu(step: string): void;
}

/** The steps nobody gets priority in. */
const NO_STOP = ["untap", "cleanup"];

export type GameSlots = {
  /** Answers to what the engine asks (F6). */
  questions: (props: SlotProps) => ReactNode;
  /** Graveyard, exile and the other card viewers (F6). */
  viewers: (props: SlotProps & { open: { username: string; zone: string } | null; close(): void }) => ReactNode;
  /** The stack panel, and the arrows over the board (F5). */
  stack: (props: SlotProps) => ReactNode;
  arrows: (props: SlotProps) => ReactNode;
  /** What a tap on the phase strip does (F7). */
  phase: (props: SlotProps & { menu(step: string): void }) => PhaseActions | undefined;
  /** Buddy, log and game menu (F8). */
  buddy: (props: SlotProps) => ReactNode;
  log: (props: SlotProps) => ReactNode;
  menu: (props: SlotProps & { settings: Settings; close(): void; logInList: boolean }) => ReactNode;
};

function PlainQuestions({ controller, board, state }: SlotProps) {
  const view = controller.asked();
  const question = controller.question();
  if (state.ask) return <Ask key={state.ask.cardId} controller={controller} ask={state.ask} />;
  if (board.pregame) return <Pregame controller={controller} state={state} />;
  return view && question ? <Question controller={controller} view={view} state={state} /> : null;
}

export const defaultSlots: GameSlots = {
  // called, not mounted: nothing asked is nothing drawn
  questions: PlainQuestions,
  viewers: () => null,
  stack: (props) =>
    props.board.stack.length ? (
      <StackPanel {...props} rowActions={(object) => <StackRowActions {...props} object={object} />} footerActions={<StackFooterActions {...props} />} />
    ) : null,
  arrows: ({ board, state }) => (
    <>
      <BigSpell board={board} />
      <ArrowLayer board={board} specs={arrowSpecs(board, state)} aim={aimOf(board, state)} />
      <MotionLayer board={board} />
    </>
  ),
  phase: ({ controller, menu }) => {
    const passing = serverOf(controller.rules);
    if (!passing) return undefined;
    const allowed = (step: string) => {
      if (!NO_STOP.includes(step)) return true;
      controller.notify("no stop there: nobody gets priority in it");
      return false;
    };
    return {
      tap: (step) => void (allowed(step) && passing.cycle(step)),
      hold: (step) => void (allowed(step) && passing.passUntilStep(step)),
      menu: (step) => void (allowed(step) && menu(step)),
    };
  },
  buddy: () => null,
  log: ({ controller, board, state }) =>
    uiOf(controller).get().log ? (
      <LogPanel
        lines={logLines(state.log.entries, board.you ?? "")}
        show={(card) => uiOf(controller).set({ card })}
        close={() => uiOf(controller).set({ log: false })}
      />
    ) : null,
  menu: (props) => <MenuItems {...props} />,
};
