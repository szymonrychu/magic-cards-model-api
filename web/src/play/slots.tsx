// The named places of the game page that other parts plug into. Each gets the
// controller and the page's state; replace a default to plug in.
import type { ReactNode } from "react";
import { ArrowLayer } from "../arrows/ArrowLayer";
import { aimOf, arrowSpecs } from "../arrows/specs";
import { MotionLayer } from "../motion/MotionLayer";
import { BigSpell } from "../stack/BigSpell";
import { StackPanel } from "../stack/StackPanel";
import type { Board } from "../api/types";
import type { Controller } from "../game/controller";
import type { State } from "../game/store";
import { QuestionHost } from "../questions/QuestionHost";
import { CardViewers, type ViewerRequest } from "../viewers/CardViewers";

export interface SlotProps {
  controller: Controller;
  board: Board;
  state: State;
}

export type GameSlots = {
  /** The window of the question standing (F6). */
  questions: (props: SlotProps) => ReactNode;
  /** Graveyard, exile and the other card viewers (F6). */
  viewers: (props: SlotProps & { open: ViewerRequest | null; close(): void }) => ReactNode;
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

export const defaultSlots: GameSlots = {
  questions: ({ controller }) => <QuestionHost controller={controller} mainGives />,
  viewers: ({ controller, open, close }) => <CardViewers controller={controller} request={open} onClose={close} />,
  stack: (props) => (props.board.stack.length ? <StackPanel {...props} /> : null),
  arrows: ({ board, state }) => (
    <>
      <BigSpell board={board} />
      <ArrowLayer board={board} specs={arrowSpecs(board, state)} aim={aimOf(board, state)} />
      <MotionLayer board={board} />
    </>
  ),
  phase: () => undefined,
  buddy: () => null,
  log: () => null,
  menu: () => null,
};
