/** The sentences the log and "since you left" show. */
import type { LogEntry } from "../api/types";

export interface LogLine {
  seq: number;
  /** Words, with the cards among them by their full names. */
  parts: (string | { card: string })[];
  reason?: string;
  /** Nothing worth reading on return, such as a bare pass. */
  quiet?: boolean;
}

/** The ledger's rows as sentences. The builder comes with the replay
 * (webui/f12-replay, `log/sentences.ts`); until then there are none. */
// eslint-disable-next-line @typescript-eslint/no-unused-vars
export function logLines(_entries: LogEntry[], _you: string): LogLine[] {
  return [];
}
