import * as raw from "../../../ui/control.js";
import type { Board, Card, Question } from "../api/types";

export const control = raw as unknown as {
  decidesFor(board: Board): Set<string>;
  holdsPriority(board: Board): boolean;
  decisionIsMine(board: Board, question: Question | null | undefined): boolean;
  actingAs(board: Board): string;
  actingForCard(board: Board, card: Card): string | null;
  actionPlayer(board: Board, card: Card): string;
  controlledHand(board: Board, player: string): Card[];
};
