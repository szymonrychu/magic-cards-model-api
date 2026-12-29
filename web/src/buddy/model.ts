import type { LogEntry } from "../api/types";
import { advice, type Advice } from "../logic/api";

export type Proposal = Advice & {
  reason: string;
  /** The cards it speaks about, the one it points at first. */
  cards: string[];
};

const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/g;

/** The buddy's proposal to show now, or null: none, a pass, already taken or
 * dismissed, or the board has moved on since it was made. */
export function proposalOf(log: LogEntry[], you: string, dismissed: number): Proposal | null {
  const found = advice.currentAdvice(log, you) as (Advice & { reasoning?: string | null }) | null;
  if (!found || found.seq <= dismissed || !advice.isFresh(found, log)) return null;
  const path = advice.withoutUid(found.path);
  if (path.endsWith("/pass-priority")) return null;
  const taken = log.some((entry) => entry.action === "advice_approved" && entry.detail?.advice_seq === found.seq);
  if (taken) return null;
  const cards = [...new Set(`${JSON.stringify(found.body ?? {})} ${path.replace(/^.*\/games\/[^/]+/, "")}`.match(UUID) ?? [])];
  const reason = (found.reasoning ?? "").trim();
  return { ...found, reason: reason.length > 240 ? `${reason.slice(0, 237)}...` : reason, cards };
}
