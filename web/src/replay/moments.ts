/** Where the turns and the review's turning points lie on the steps. Pure. */
type Step = { actor: string | null; entry: Record<string, unknown> };
type Row = { action: string; detail?: Record<string, unknown> | null };

export interface Moment {
  /** Index of the step it belongs to. */
  step: number;
  turn: number;
  player: string;
  action: string;
  why: string;
}

export interface TurnMark {
  step: number;
  turn: number;
}

const turnOf = (step: Step) => (typeof step.entry.turn === "number" ? step.entry.turn : null);

export function turnMarks(steps: Step[]): TurnMark[] {
  const marks: TurnMark[] = [];
  steps.forEach((step, index) => {
    const turn = turnOf(step);
    if (turn !== null && turn !== marks.at(-1)?.turn) marks.push({ step: index, turn });
  });
  return marks;
}

/** The turning points the AI review named, in step order; none without a review.
 * A point names a turn and a player: it lands on that player's first step of the
 * turn, else on the turn's first step. */
export function keyMoments(entries: Row[], steps: Step[]): Moment[] {
  const moments: Moment[] = [];
  for (const row of entries) {
    if (row.action !== "ai_review") continue;
    const points = (row.detail?.turning_points ?? {}) as Record<string, Array<Record<string, unknown>>>;
    for (const [player, list] of Object.entries(points)) {
      for (const point of list) {
        const turn = Number(point.turn);
        const own = steps.findIndex((s) => turnOf(s) === turn && s.actor === player);
        const step = own >= 0 ? own : steps.findIndex((s) => turnOf(s) === turn);
        if (step >= 0) moments.push({ step, turn, player, action: String(point.action ?? ""), why: String(point.why ?? "") });
      }
    }
  }
  return moments.sort((a, b) => a.step - b.step);
}
