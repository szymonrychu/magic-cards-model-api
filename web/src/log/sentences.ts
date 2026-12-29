/** A ledger row in a readable sentence, for the replay and the game log. Pure.
 * A row names cards by id, so the names are read off the snapshots: what left
 * a hand, what came onto the stack, what stands in combat. */

export interface Snapshot {
  battlefield?: string[];
  hands?: Record<string, string[]>;
  stack?: { name?: string; controller?: string; targets?: string[] }[];
  graveyards?: Record<string, string[]>;
  combat?: string[];
}

export interface LedgerRow {
  seq: number;
  action: string;
  detail?: Record<string, unknown> | null;
  reasoning?: string | null;
  snapshot?: Snapshot | null;
}

/** Words, with the cards among them by their full names. */
export type Part = string | { card: string };

export interface Line {
  parts: Part[];
  /** Why, in the seat's or the engine's words. */
  reason: string;
  /** A pass with nothing worth reading: many are folded into one line. */
  quiet: boolean;
}

const UUID = /[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}/g;
/** The scripted opponent signs its reasons; the signature says nothing. */
const SIGNATURE = /^baseline:\s*/;

export const shortName = (card: string) => card.split(",")[0];
export const plain = (parts: Part[]) => parts.map((p) => (typeof p === "string" ? p : shortName(p.card))).join("");

/** The cards of `before` that are no longer in `after`, one for one. */
function gone(before: string[] = [], after: string[] = []): string[] {
  const left = [...after];
  return before.filter((name) => {
    const at = left.indexOf(name);
    if (at >= 0) left.splice(at, 1);
    return at < 0;
  });
}

/** `controller: name (tapped) [2/1] (loyalty=3)` as controller and name. */
function permanent(line: string) {
  const [controller, ...rest] = line.split(": ");
  const name = rest.join(": ").split(/ \(| \[| dmg:/)[0];
  return { controller, name, planeswalker: /\(([^()]*, )?loyalty=/.test(line) };
}

/** The planeswalker an id stands for, when that player has just the one. */
export function namedDefenders(line: string, snapshot: Snapshot, attackedBy: string): string {
  const theirs = (snapshot.battlefield ?? []).map(permanent).filter((p) => p.planeswalker && p.controller !== attackedBy);
  return line.replace(UUID, theirs.length === 1 ? theirs[0].name : "a planeswalker");
}

/** `attacker -> defender (blocked by a, b)` */
function fight(line: string) {
  const [, attacker = "", defender = "", blockers = ""] = /^(.*?) -> (.*?)(?: \(blocked by (.*)\))?$/.exec(line) ?? [];
  return { attacker, defender, blockers };
}

/** Names joined by ", " that have commas of their own, told apart by what is on
 * the battlefield. */
function namesIn(list: string, snapshot: Snapshot): string[] {
  const known = (snapshot.battlefield ?? []).map((l) => permanent(l).name).sort((a, b) => b.length - a.length);
  const out: string[] = [];
  let rest = list;
  while (rest) {
    const name = known.find((n) => rest === n || rest.startsWith(`${n}, `)) ?? rest.split(", ")[0];
    out.push(name);
    rest = rest.slice(name.length + 2);
  }
  return out;
}

/** How many later rows may still be showing what a command did: one that stops
 * to ask has not moved its cards yet. */
const LATER = 6;

function words(row: LedgerRow, before: Snapshot, later: Snapshot[], viewer: string): Part[] {
  const detail = row.detail ?? {};
  const after = row.snapshot ?? {};
  const player = String(detail.player ?? "");
  const you = player === viewer;
  const person = (name: string) => (name === viewer ? "you" : name.charAt(0).toUpperCase() + name.slice(1));
  const who = you ? "You" : person(player);
  const whose = you ? "your" : `${person(player)}'s`;
  const does = (verb: string, third = `${verb}s`) => `${who} ${you ? verb : third}`;
  // the live log hides the names in the opponent's hand
  const card = (name: string | undefined, otherwise: string): Part => (name && name !== "<hidden>" ? { card: name } : otherwise);
  const seen = [after, ...later];
  const left = () => seen.map((s) => gone(before.hands?.[player], s.hands?.[player])[0]).find((name) => name);
  /** What this command put on the stack. */
  const stacked = () => ((after.stack?.length ?? 0) > (before.stack?.length ?? 0) ? after.stack?.at(-1) : undefined);
  const aimed = (targets: string[] = []): Part[] =>
    targets.flatMap((target, i) => [
      i ? " and " : " at ",
      after.hands && target in after.hands ? person(target) : { card: target },
    ]);
  const refused = detail.allowed === false;
  const trying = (verb: string) => `${does("try", "tries")} to ${verb}`;

  switch (row.action) {
    case "create_game":
      return ["The game starts."];
    case "mulligan_declared":
      return [detail.take ? `${does("take")} a mulligan.` : `${does("keep")} ${you ? "your" : "the"} hand.`];
    case "opening_hand_done":
      return [`${who} ${you ? "are" : "is"} ready.`];
    case "plan_declared":
      return [`${does("state")} a plan.`];
    case "play_land":
      return [refused ? `${trying("play")} ` : `${does("play")} `, card(left(), "a land"), "."];
    case "cast": {
      const spell = stacked();
      const from = detail.from_zone && detail.from_zone !== "hand" ? ` from the ${String(detail.from_zone)}` : "";
      return [refused ? `${trying("cast")} ` : `${does("cast")} `, card(spell?.name ?? left(), "a spell"), from, ...aimed(spell?.targets), "."];
    }
    case "activate":
    case "activate_ability": {
      const ability = stacked();
      return ability?.name
        ? [`${does("use")} `, { card: ability.name }, ...aimed(ability.targets), "."]
        : [refused ? `${trying("use an ability")}.` : `${does("use")} an ability.`];
    }
    case "attack": {
      const declared = (detail.attackers ?? []) as unknown[];
      if (refused) return [`${trying("attack")}.`];
      if (!declared.length) return [you ? "You do not attack." : `${who} does not attack.`];
      const board = seen.find((s) => s.combat?.length) ?? after;
      const fights = (board.combat ?? []).map((line) => fight(namedDefenders(line, board, player)));
      if (!fights.length) return [`${does("attack")} with ${declared.length} creature${declared.length > 1 ? "s" : ""}.`];
      const defenders = new Set(fights.map((f) => f.defender));
      const [defender] = defenders;
      const at: Part = defenders.size > 1 ? "" : after.hands && defender in after.hands ? person(defender) : { card: defender };
      const others = fights.length - 1;
      return [
        `${does("attack")}${at ? " " : ""}`,
        at,
        " with ",
        { card: fights[0].attacker },
        others ? ` and ${others} other${others > 1 ? "s" : ""}` : "",
        ".",
      ];
    }
    case "declare_blockers": {
      if (refused) return [`${trying("block")}; it is refused.`];
      if (!((detail.blocks ?? []) as unknown[]).length) return [you ? "You do not block." : `${who} does not block.`];
      const board = seen.find((s) => s.combat?.some((line) => fight(line).blockers)) ?? after;
      const blocked = (board.combat ?? []).map(fight).filter((f) => f.blockers);
      if (!blocked.length) return [`${does("block")}.`];
      return [
        `${does("block")} `,
        ...blocked.flatMap((f, i): Part[] => [
          i ? "; " : "",
          { card: f.attacker },
          " with ",
          ...namesIn(f.blockers, board).flatMap((name, j): Part[] => [j ? " and " : "", { card: name }]),
        ]),
        ".",
      ];
    }
    case "decide":
      return decision(detail, before, seen, { player, who, does, person });
    case "pass_priority":
    case "advance":
    case "resolve_top":
    case "state_based_actions": {
      const resolved = String(detail.resolved ?? "");
      if (resolved) {
        // the last "'s" before "... ability": a card may have one in its own name
        const [, name = resolved, ability] = /^(.+)'s ([^']*ability)$/.exec(resolved) ?? [];
        return [{ card: name }, ability ? `'s ${ability} resolves.` : " resolves."];
      }
      return [player ? `${does("pass", "passes")}.` : "The game moves on."];
    }
    case "cycle":
    case "foretell":
    case "plot":
    case "suspend":
      return [`${does(row.action)} `, card(left(), "a card"), "."];
    case "crew":
    case "equip":
    case "station":
    case "reconfigure":
    case "companion":
    case "level_up":
    case "unlock_door":
    case "turn_face_up": {
      const source = stacked()?.name;
      const what: Record<string, [string, string]> = {
        crew: ["crew a vehicle", "crews a vehicle"],
        equip: ["equip a creature", "equips a creature"],
        station: ["station a permanent", "stations a permanent"],
        reconfigure: ["reconfigure a permanent", "reconfigures a permanent"],
        companion: ["take your companion", "takes a companion"],
        level_up: ["level up a permanent", "levels up a permanent"],
        unlock_door: ["unlock a door", "unlocks a door"],
        turn_face_up: ["turn a card face up", "turns a card face up"],
      };
      const [mine, theirs] = what[row.action];
      return [`${who} ${you ? mine : theirs}`, ...(source ? [" with ", { card: source }] : []), "."];
    }
    case "concede":
      return [`${does("concede")}.`];
    case "game_over":
      return [detail.winner ? `${detail.winner === viewer ? "You win" : `${person(String(detail.winner))} wins`} the game.` : "The game is a draw."];
    case "advice":
      return [`Advice for ${person(player)}.`];
    case "advice_approved":
      return [`${does("follow")} the advice.`];
    case "ai_review":
      return [`AI review of ${whose} play.`];
    case "ai_review_failed":
      return [`No AI review of ${whose} play.`];
    case "game_reflection":
    case "reflection":
    case "post_game_reflection":
      return [`${does("look")} back on the game.`];
    case "report_problem":
      return [`${does("report")} a problem.`];
    case "pregame_overruled":
      return ["A decision before the game was overruled."];
    default:
      if (row.action.startsWith("script_")) return ["A prepared play runs."];
      return [`${player ? `${who}: ` : ""}${row.action.replaceAll("_", " ")}.`];
  }
}

interface Speaker {
  player: string;
  who: string;
  does(verb: string, third?: string): string;
  person(name: string): string;
}

/** The answer to a question the game asked. */
function decision(detail: Record<string, unknown>, before: Snapshot, seen: Snapshot[], { player, does, person }: Speaker): Part[] {
  const [after] = seen;
  const kind = String(detail.kind ?? "");
  const prompt = String(detail.prompt ?? "");
  if (detail.allowed === false) return [`${does("answer")}, and it is refused.`];
  switch (kind) {
    case "surveil":
    case "scry":
      return [`${does(kind)}.`];
    case "choose_targets": {
      const source = /^choose targets? for (.+)$/.exec(prompt)?.[1];
      // the object the question was about, with what it now points at
      const aimedAt = (s: Snapshot) => [...(s.stack ?? [])].reverse().find((o) => o.name === source)?.targets ?? [];
      const targets = seen.map(aimedAt).find((t) => t.length) ?? [];
      return [
        `${does("choose")}${targets.length ? " " : " a target"}`,
        ...targets.flatMap((t, i): Part[] => [i ? " and " : "", after.hands && t in after.hands ? person(t) : { card: t }]),
        ...(source ? [" for ", { card: source }] : []),
        ".",
      ];
    }
    case "order_triggers":
      return [`${does("order")} the triggered abilities.`];
    case "pay_energy":
      return [detail.accept ? `${does("pay", "pays")} ${/\d+/.exec(prompt)?.[0] ?? ""} energy.` : `${does("decline")} to pay energy.`];
    case "pay_energy_amount":
      return [`${does("pay", "pays")} ${Number(detail.energy_amount ?? 0) || "no"} energy.`];
    case "pay_life":
      return [detail.accept === false ? `${does("decline")} to pay life.` : `${does("pay", "pays")} ${/\d+/.exec(prompt)?.[0] ?? ""} life.`];
    case "choose_a_mode":
    {
      const choice = String(detail.choice ?? "a mode").replace(/\.$/, "");
      return [choice.startsWith("Choose ") ? `${does("choose")} ${choice.slice(7)}.` : `${does("choose")}: ${choice}.`];
    }
  }
  if (prompt.startsWith("discard")) {
    const cards = gone(before.hands?.[player], after.hands?.[player]);
    return [`${does("discard")} `, ...(cards.length ? cards.flatMap((name, i): Part[] => [i ? " and " : "", { card: name }]) : [prompt.replace("discard ", "").replace("card(s)", "card")]), "."];
  }
  if (prompt.startsWith("search your library")) return [`${does("search", "searches")} the library.`];
  if (prompt.includes("while searching your library")) return [`${does("pick")} from the library.`];
  return [prompt ? `${does("answer")}: ${prompt.replace(/ \(CR [^)]*\)/g, "")}.` : `${does("make")} a choice.`];
}

/** The sentence of every row, by its number; rows in order. */
export function sentences(rows: LedgerRow[], viewer: string): Map<number, Line> {
  const out = new Map<number, Line>();
  let before: Snapshot = {};
  for (const [at, row] of rows.entries()) {
    const later = rows.slice(at + 1, at + 1 + LATER).flatMap((r) => r.snapshot ?? []);
    const detail = row.detail ?? {};
    const said = (row.reasoning ?? "").replace(SIGNATURE, "");
    const passing = (row.action === "pass_priority" || row.action === "advance") && !detail.resolved && detail.allowed !== false;
    const boilerplate = !row.reasoning || SIGNATURE.test(row.reasoning);
    const why = detail.allowed === false && detail.reason ? `Refused: ${String(detail.reason)}` : "";
    out.set(row.seq, {
      parts: words(row, before, later, viewer).filter((part) => part !== ""),
      reason: [said, why].filter(Boolean).join("\n"),
      quiet: passing && boilerplate,
    });
    if (row.snapshot) before = row.snapshot;
  }
  return out;
}
