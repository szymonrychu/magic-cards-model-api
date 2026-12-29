// The plain way to answer what the engine asks, until the question widgets
// (F6) replace it on the game page. The debug page uses it too.
import { useState } from "react";
import type { Controller } from "../game/controller";
import type { State } from "../game/store";
import { decisions, type Control, type ViewModel } from "../logic/decisions";

export function Ask({ controller, ask }: { controller: Controller; ask: NonNullable<State["ask"]> }) {
  const [x, setX] = useState(ask.minimum);
  return (
    <p>
      X for {ask.name} <input type="number" min={ask.minimum} value={x} onChange={(e) => setX(Number(e.target.value))} />
      <button onClick={() => controller.special(ask.cardId, ask.keyword, x)}>Set X</button>
    </p>
  );
}

export function Pregame({ controller, state }: { controller: Controller; state: State }) {
  const board = state.board!;
  const you = board.you ?? "";
  const pregame = board.pregame!;
  const hand = board.hands[you] ?? [];
  const bottom = (state.decisionDraft.bottom as string[] | undefined) ?? [];
  const owed = pregame.cards_to_bottom?.[you] ?? 0;
  const mine = pregame.step === "mulligan" && pregame.awaiting_mulligan.includes(you);
  return (
    <div data-testid="decision-window">
      {mine && (
        <>
          {owed > 0 &&
            hand.map((card) => (
              <button
                key={card.id}
                aria-pressed={bottom.includes(card.id!)}
                onClick={() => controller.setDraft({ bottom: decisions.toggleChoice(bottom, card.id!, owed) })}
              >
                bottom {card.name}
              </button>
            ))}
          <button disabled={bottom.length !== owed} onClick={() => controller.pregame.mulligan(false, bottom)}>
            Keep
          </button>
          <button disabled={!pregame.can_mulligan?.[you]} onClick={() => controller.pregame.mulligan(true)}>
            Mulligan
          </button>
        </>
      )}
      {pregame.opening_hand_actor === you && (
        <>
          {(pregame.opening_hand_options[you] ?? []).map((option) => (
            <button key={option.card_id} onClick={() => controller.pregame.openingHandAction(option.card_id)}>
              {option.prompt}
            </button>
          ))}
          <button onClick={() => controller.pregame.openingHandFinish()}>Done</button>
        </>
      )}
    </div>
  );
}

export function Question({ controller, view, state }: { controller: Controller; view: ViewModel; state: State }) {
  return (
    <div data-testid="decision-window">
      <p>
        {view.title}: {view.prompt}
      </p>
      {view.controls.map((control, i) => (
        <Answer key={i} controller={controller} control={control} state={state} />
      ))}
      {view.submit && (
        <button data-testid="decision-confirm" disabled={!view.submit.enabled} onClick={() => controller.decide()}>
          {view.submit.label}
        </button>
      )}
      {view.secondary && (
        <button data-testid="decision-secondary" onClick={() => controller.decide(view.secondary!.answer)}>
          {view.secondary.label}
        </button>
      )}
    </div>
  );
}

function Answer({ controller, control, state }: { controller: Controller; control: Control; state: State }) {
  const draft = state.decisionDraft;
  const pick = (id: string, label: string, on: boolean, press: () => void, disabled = false) => (
    <button key={id} data-pick aria-pressed={on} disabled={disabled} onClick={press}>
      {label}
    </button>
  );
  if (control.type === "options") {
    const chosen = control.items.filter((i) => i.selected).map((i) => i.id);
    return control.items.map((item) =>
      pick(
        item.id,
        item.label,
        item.selected,
        () =>
          controller.setDraft(
            control.multi
              ? { card_ids: item.selected ? chosen.filter((id) => id !== item.id) : [...chosen, item.id] }
              : { choice: item.id },
          ),
        item.disabled,
      ),
    );
  }
  if (control.type === "number") {
    return (
      <input type="number" min={control.min} value={control.value} onChange={(e) => controller.setDraft({ amount: Number(e.target.value) })} />
    );
  }
  if (control.type === "text") {
    return <input value={control.value} onChange={(e) => controller.setDraft({ choice: e.target.value })} />;
  }
  if (control.type === "split") {
    const moved = control.cards.filter((c) => c.moved).map((c) => c.id);
    return control.cards.map((card) =>
      pick(card.id, `${card.label} (${card.moved ? control.movedLabel : control.keptLabel})`, card.moved, () =>
        controller.setDraft({ moved: card.moved ? moved.filter((id) => id !== card.id) : [...moved, card.id] }),
      ),
    );
  }
  if (control.type === "order") {
    const order = (draft.order as string[] | undefined) ?? [];
    return control.items.map((item) =>
      pick(item.id, `${item.position + 1 || "-"} ${item.label}`, item.selected, () =>
        controller.setDraft({ order: item.selected ? order.filter((id) => id !== item.id) : [...order, item.id] }),
      ),
    );
  }
  if (control.type === "damage") {
    const damage = (draft.damage as Record<string, number> | undefined) ?? {};
    return control.rows.map((row) => (
      <label key={row.key}>
        {row.label}{" "}
        <input type="number" min={0} value={row.amount} onChange={(e) => controller.setDraft({ damage: { ...damage, [row.key]: Number(e.target.value) } })} />
      </label>
    ));
  }
  return <p>Pick on the board: {control.slots.map((s) => `${s.label} ${s.targets.join(" ")}`).join("; ")}</p>;
}
