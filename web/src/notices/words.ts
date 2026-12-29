/** Every notice the engine reports, in words. Wording from PR 67. */
import type { LogEntry } from "../api/types";

export type EngineNotice = {
  kind?: string;
  notice_kind?: string;
  source_name?: string | null;
  card_name?: string | null;
  text?: string | null;
  clause?: string | null;
  condition?: string | null;
};

const name = (n: EngineNotice) => {
  const said = n.source_name || n.card_name;
  return said && said !== "<hidden>" ? said : "A card";
};

function quoted(n: EngineNotice): string {
  const value = [n.text, n.clause, n.condition].find((v) => typeof v === "string" && v.trim() && v !== "<hidden>");
  return value ? ` ("${value}")` : "";
}

const TARGETING: Record<string, (n: EngineNotice) => string> = {
  unparsed_targets: (n) =>
    `${name(n)}: a targeting restriction${quoted(n)} could not be read, so its ability went on the stack with no target chosen. Reported as an engine gap.`,
  no_legal_targets: (n) =>
    `${name(n)}: nothing on the board was a legal target${quoted(n)}, and that target was optional, so its ability went on the stack having chosen none. That is the rule, not a bug.`,
  mandatory_target_missing: (n) =>
    `${name(n)}: nothing on the board was a legal target${quoted(n)}, and that target was not optional, so the ability never went on the stack at all and does nothing. That is the rule, not a bug.`,
  unreadable_aura_target: (n) =>
    `${name(n)}: the engine could not work out what this Aura attaches to${quoted(n)}, so it went to its owner's graveyard instead of entering the battlefield. Reported as an engine gap.`,
};

const OWN: Record<string, (n: EngineNotice) => string> = {
  unmodeled_trigger_effect_notices: (n) => `${name(n)}: the engine could not read this card's text, so it did nothing. Reported as an engine gap.`,
  layer_remainder_notices: (n) => `${name(n)}: part of its resolving text could not be read, so that part did nothing. Reported as an engine gap.`,
  search_description_notices: (n) => `${name(n)}: a search's card description could not be read, so the search did not run at all. Reported as an engine gap.`,
  unreadable_copy_exception_notices: (n) => `${name(n)}: a copy's "except ..." clause could not be read, so it entered as a plain copy. Reported as an engine gap.`,
  unreadable_counter_amount_notices: (n) => `${name(n)}: a counter amount could not be evaluated, so no counters were placed. Reported as an engine gap.`,
  keyword_line_notices: (n) => `${name(n)}: part of a computed ability line could not be read as a keyword. Reported as an engine gap.`,
  targeting_notices: (n) => (TARGETING[n.notice_kind ?? ""] ?? TARGETING.unparsed_targets)(n),
};

/** A kind nobody has written words for is named after the engine's own list,
 * so one added tomorrow still reads. */
export function noticeMessage(n: EngineNotice): string {
  const own = OWN[n.kind ?? ""];
  if (own) return own(n);
  const gap = String(n.kind || "notice")
    .replace(/_notices$/, "")
    .replace(/_/g, " ");
  return `${name(n)}: the engine hit a gap reading its ${gap}${quoted(n)} and refused to guess rather than act on it, so that part of the card did nothing. Reported as an engine gap.`;
}

/** The game's notices, each sentence once with how often it came. */
export function noticesOf(log: LogEntry[]): { text: string; times: number }[] {
  const seen = new Map<string, number>();
  for (const entry of log) {
    for (const notice of (entry.detail?.notices as EngineNotice[] | undefined) ?? []) {
      const text = noticeMessage(notice);
      seen.set(text, (seen.get(text) ?? 0) + 1);
    }
  }
  return [...seen].map(([text, times]) => ({ text, times }));
}
