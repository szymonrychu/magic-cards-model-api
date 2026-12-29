import { PhaseIcon, STEPS } from "./phaseIcons";
import type { Rect } from "./layout";

export interface Stops {
  mine: string[];
  theirs: string[];
}

export interface PhaseStripProps {
  area: Rect;
  columns: number;
  /** The engine's step; first strike damage lights the damage icon. */
  step: string;
  stops: Stops;
  onPhase?: (step: string) => void;
}

export function stepName(step: string): string {
  return STEPS.find((s) => s.id === step)?.name ?? step.replaceAll("_", " ");
}

export function PhaseStrip({ area, columns, step, stops, onPhase }: PhaseStripProps) {
  const rows = Math.ceil(STEPS.length / columns);
  const icon = Math.floor(Math.min((area.w / columns) * 0.7, (area.h / rows) * 0.62, 34));
  return (
    <div
      className="phase-strip"
      data-testid="phase-strip"
      role="group"
      aria-label="Turn steps"
      style={{
        left: area.x,
        top: area.y,
        width: area.w,
        height: area.h,
        gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))`,
        gridTemplateRows: `repeat(${rows}, minmax(0, 1fr))`,
      }}
    >
      {STEPS.map((s) => {
        const theirs = stops.theirs.includes(s.id);
        const mine = stops.mine.includes(s.id);
        const note = s.noStop
          ? "no stop, nobody gets priority here"
          : `stop: ${mine && theirs ? "both turns" : mine ? "my turn" : theirs ? "their turn" : "off"}`;
        return (
          <button
            key={s.id}
            type="button"
            className={`step${s.id === step ? " is-current" : ""}${s.noStop ? " no-stop" : ""}`}
            data-testid={`step-${s.id}`}
            aria-current={s.id === step ? "step" : undefined}
            aria-label={`${s.name}, ${note}`}
            title={`${s.name} (${note})`}
            onClick={() => !s.noStop && onPhase?.(s.id)}
          >
            {theirs && <i className="stop stop-theirs" />}
            <span style={{ width: icon, height: icon }}>
              <PhaseIcon paths={s.paths} />
            </span>
            {mine && <i className="stop stop-mine" />}
          </button>
        );
      })}
    </div>
  );
}
