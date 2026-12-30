/** What an object on the stack says about itself. */
import type { Board } from "../api/types";

export type StackObject = Board["stack"][number];

export function whose(object: StackObject, you: string): string {
  return object.controller === you ? "You" : (object.controller ?? "");
}

/** CR 113.3: what kind of ability this is; nothing for a spell. */
export function abilityKind(object: StackObject): string {
  const kind = "activation" in object ? object.activation : null;
  return kind ? (kind === "activated" ? "Activated" : "Triggered") : "";
}

export function textOf(object: StackObject): string {
  return ("text" in object ? object.text : object.oracle_text) ?? "";
}

export function targetWords(object: StackObject, you: string): string[] {
  const states = object.target_states ?? [];
  return (object.target_refs ?? []).map((ref, i) => {
    const state = states[i];
    const name = ref.kind === "player" && ref.id === you ? "you" : ref.name;
    const where = state?.zone === "graveyard" || state?.zone === "exile" ? ` in ${state.zone}` : "";
    const share = state?.amount ? `${state.amount} to ` : "";
    return `${share}${name}${where}${state && !state.legal ? " (not legal now)" : ""}`;
  });
}

export function facts(object: StackObject): string[] {
  const out: string[] = [];
  if (object.x_value !== null && object.x_value !== undefined) out.push(`X = ${object.x_value}`);
  for (const mode of object.modes ?? []) out.push(mode.text ?? `Mode ${mode.number}`);
  if ("is_copy" in object && object.is_copy) out.push("Copy");
  return out;
}

export function picture(object: StackObject, board: Board, size: "art_crop" | "large"): string | null {
  const own = "image" in object ? (size === "art_crop" ? (object.art_crop ?? object.image) : object.image) : null;
  if (own) return own.replace(/size=[a-z_]+/, `size=${size}`);
  const source = "source" in object ? object.source : null;
  const name = source?.name ?? object.name;
  const seen = board.battlefield.find((c) => c.id === source?.id);
  const url = seen && (size === "art_crop" ? (seen.art_crop ?? seen.image) : seen.image);
  if (url) return url.replace(/size=[a-z_]+/, `size=${size}`);
  return name ? `/api/card-art?name=${encodeURIComponent(name)}&size=${size}` : null;
}
