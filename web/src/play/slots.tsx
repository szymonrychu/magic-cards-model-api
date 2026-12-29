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
import { QuestionHost } from "../questions/QuestionHost";
import { CardViewers, type ViewerRequest } from "../viewers/CardViewers";
import { LogPanel } from "../log/LogPanel";
import { logLines } from "../log/lines";
import { MenuItems } from "../menu/Menu";
import { uiOf } from "../menu/ui";
import { StackFooterActions, StackRowActions } from "../passing/StackActions";
import { serverOf } from "../passing/server";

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

/** What the More list of this page's form has to hold itself. */
export interface MenuOptions {
  settings: Settings;
  close(): void;
  logInList: boolean;
  /** No Deck and Side buttons on the board. */
  decks?: (zone: "decklist" | "sideboard") => void;
  /** Report is on no button of the board. */
  report: boolean;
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
  phase: (props: SlotProps & { menu(step: string): void }) => PhaseActions | undefined;
  /** Buddy, log and game menu (F8). */
  buddy: (props: SlotProps) => ReactNode;
  log: (props: SlotProps) => ReactNode;
  menu: (props: SlotProps & MenuOptions) => ReactNode;
};

export const defaultSlots: GameSlots = {
  questions: ({ controller }) => <QuestionHost controller={controller} mainGives />,
  viewers: ({ controller, open, close }) => <CardViewers controller={controller} request={open} onClose={close} />,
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
  phase: ({ controller, board, menu }) => {
    const passing = serverOf(controller.rules);
    // an ended game has no stops to set
    if (!passing || board.winner || board.drawn) return undefined;
    const allowed = (step: string) => {
      if (!NO_STOP.includes(step)) return true;
      controller.notify("No stop here: nobody gets priority");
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
