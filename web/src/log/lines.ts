/** The sentences the log and "since you left" show. */
import type { LogEntry } from "../api/types";
import { sentences, type LedgerRow, type Line } from "./sentences";

export type LogLine = Line & { seq: number };

export function logLines(entries: LogEntry[], you: string): LogLine[] {
  const rows = entries as unknown as LedgerRow[];
  // what another seat tried and was refused did not happen; the replay still says it
  const refused = new Set(rows.filter((r) => r.detail?.allowed === false && r.detail.player !== you).map((r) => r.seq));
  return [...sentences(rows, you)].filter(([seq]) => !refused.has(seq)).map(([seq, line]) => ({ seq, ...line }));
}
