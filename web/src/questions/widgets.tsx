/** The bodies of the question window: number, option list, divide a total. */
import { useEffect, useState } from "react";
import type { Question } from "../api/types";
import type { Control, DecisionDraft } from "../logic/decisions";
import { config, http } from "../logic/api";
import { optionText } from "./words";

export function Stepper({ label, value, min, max, onChange }: { label: string; value: number; min: number; max: number | null; onChange: (n: number) => void }) {
  return (
    <span className="stepper">
      <button type="button" aria-label={`Less ${label}`} disabled={value <= min} onClick={() => onChange(value - 1)}>
        -
      </button>
      <input
        type="number"
        inputMode="numeric"
        aria-label={label}
        min={min}
        max={max ?? undefined}
        value={value}
        onChange={(e) => onChange(Math.trunc(Number(e.target.value)) || 0)}
      />
      <button type="button" aria-label={`More ${label}`} disabled={max !== null && value >= max} onClick={() => onChange(value + 1)}>
        +
      </button>
    </span>
  );
}

export function NumberBody({ control, setDraft }: { control: Extract<Control, { type: "number" }>; setDraft: (patch: DecisionDraft) => void }) {
  const max = control.max;
  return (
    <div className="number">
      <Stepper label="amount" value={control.value} min={control.min} max={max} onChange={(amount) => setDraft({ amount })} />
      {max !== null && (
        <button type="button" onClick={() => setDraft({ amount: max })}>
          Max {max}
        </button>
      )}
    </div>
  );
}

/** A card name: too many to list, so it is typed with suggestions. */
export function NameBody({ value, setDraft }: { value: string; setDraft: (patch: DecisionDraft) => void }) {
  const [names, setNames] = useState<string[]>([]);
  useEffect(() => {
    if (value.length < 2) return;
    let gone = false;
    void http
      .api<{ suggestions?: string[] }>("GET", `${config.apiBase()}/card-names?q=${encodeURIComponent(value)}`)
      .then((r) => !gone && setNames(r.suggestions ?? []))
      .catch(() => {});
    return () => {
      gone = true;
    };
  }, [value]);
  return (
    <>
      <input type="text" list="question-names" aria-label="Name" autoComplete="off" value={value} onChange={(e) => setDraft({ choice: e.target.value })} />
      <datalist id="question-names">
        {names.map((n) => (
          <option key={n} value={n} />
        ))}
      </datalist>
    </>
  );
}

export function OptionsBody({ question, control, setDraft }: { question: Question; control: Extract<Control, { type: "options" }>; setDraft: (patch: DecisionDraft) => void }) {
  const [filter, setFilter] = useState("");
  const chosen = control.items.filter((i) => i.selected).map((i) => i.id);
  const shown = control.items.filter((i) => optionText(question, i.label).toLowerCase().includes(filter.trim().toLowerCase()));
  const press = (id: string, on: boolean) => () =>
    setDraft(control.multi ? { card_ids: on ? chosen.filter((c) => c !== id) : [...chosen, id] } : { choice: id });
  return (
    <>
      {control.items.length > 8 && (
        <input type="search" aria-label="Search the options" placeholder="Search" value={filter} onChange={(e) => setFilter(e.target.value)} />
      )}
      <div className="options">
        {shown.map((item) => (
          <button key={item.id} type="button" data-pick aria-pressed={item.selected} disabled={item.disabled} onClick={press(item.id, item.selected)}>
            {question.quality === "color" && <span className={`dot dot-${item.id}`} aria-hidden="true" />}
            {optionText(question, item.label)}
          </button>
        ))}
      </div>
    </>
  );
}

export function DivideBody({ control, setDraft }: { control: Extract<Control, { type: "damage" }>; setDraft: (patch: DecisionDraft) => void }) {
  const damage = Object.fromEntries(control.rows.map((r) => [r.key, r.amount]));
  const { total, power } = control as unknown as { total: number; power: number };
  return (
    <ul className="divide">
      {control.rows.map((row) => {
        const lethal = (row as unknown as { lethal: number }).lethal;
        const name = (row as unknown as { name: string }).name;
        return (
          <li key={row.key}>
            <span>
              {name}
              {lethal > 0 && <small> lethal {lethal}</small>}
            </span>
            <Stepper
              label={`damage to ${name}`}
              value={row.amount}
              min={0}
              max={row.amount + Math.max(0, power - total)}
              onChange={(n) => setDraft({ damage: { ...damage, [row.key]: n } })}
            />
          </li>
        );
      })}
    </ul>
  );
}
