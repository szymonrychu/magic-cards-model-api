/** The card that asks, and its text. */
import { useEffect, useState } from "react";
import type { Board, Card, Question } from "../api/types";
import { config, http } from "../logic/api";

export function sourceCard(board: Board, question: Question): Card | undefined {
  const cards = [
    ...board.battlefield,
    ...Object.values(board.hands).flat(),
    ...Object.values(board.graveyards).flat(),
    ...board.exile,
    ...board.command,
    ...(board.stack as unknown as Card[]),
  ];
  const id = question.source_card_id;
  return cards.find((c) => c.id === id) ?? cards.find((c) => !id && !!question.source && c.name === question.source);
}

/** The text from the board, else looked up by name: the card may be gone. */
export function useSourceText(board: Board, question: Question): { name: string; text: string; named: boolean; card?: Card } | null {
  const card = sourceCard(board, question);
  const name = card?.name ?? question.source ?? "";
  const own = card?.oracle_text ?? (card as { text?: string } | undefined)?.text ?? null;
  const [looked, setLooked] = useState<Record<string, string>>({});
  useEffect(() => {
    if (!name || own !== null) return;
    void http
      .api<{ card?: { oracle_text?: string } }>("GET", `${config.apiBase()}/cards/${encodeURIComponent(name)}`)
      .then((r) => setLooked((all) => ({ ...all, [name]: r.card?.oracle_text ?? "" })))
      .catch(() => {});
  }, [name, own]);
  if (!name) return null;
  // on the stack is what asks: the ability of this source, or the spell itself
  const asking = [...board.stack].reverse().find((o) => o.kind === "ability" && !!question.source_card_id && o.source?.id === question.source_card_id);
  const ability = asking && "text" in asking ? (asking.text as string) : null;
  const spell = board.stack.some((o) => o.kind !== "ability" && o.id === question.source_card_id);
  return { name, text: ability ?? own ?? looked[name] ?? "", named: ability !== null || spell, card };
}
