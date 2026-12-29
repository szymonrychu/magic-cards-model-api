/** The sentences the log and "since you left" show. */
import type { LogEntry } from "../api/types";
import { sentences, type LedgerRow, type Line } from "./sentences";

export type LogLine = Line & { seq: number };

export function logLines(entries: LogEntry[], you: string): LogLine[] {
  return [...sentences(entries as unknown as LedgerRow[], you)].map(([seq, line]) => ({ seq, ...line }));
}
