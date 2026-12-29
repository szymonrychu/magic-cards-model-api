import type * as S from "./schema.gen";

export type Board = S.GameStateView;
export type Card = S.CardView;
export type StackEntry = Board["stack"][number];
export type Question = S.PendingDecisionView;
export type PlayPermission = Board["play_permissions"][string][number];
export type ActionRow = S.LegalActionsResponse["actions"][number];
export type Affordance = S.AffordancesResponse;
export type LogEntry = { seq: number; action?: string; detail?: Record<string, unknown>; [key: string]: unknown };
export type GameLog = { entries: LogEntry[]; lastSeq: number };
export type LogPage = { log: LogEntry[]; last_seq: number };
export type LobbyGame = S.LobbyGamesResponse["games"][number];

/** The answer of any acting route (`ActionOutcome`, `DecideResponse`, ...). */
export type Outcome = {
  allowed?: boolean | null;
  accepted?: boolean | null;
  paused?: boolean;
  pending_decision?: Question | null;
  reason?: string | null;
  tapped?: Array<{ card_id: string; name?: string }>;
  auto_answered?: { why: string } | null;
  expired?: boolean;
};
