// The board as text, driven through the controller. For tests and debugging;
// the real view replaces it.
import { useEffect, useState, useSyncExternalStore } from "react";
import type { Card } from "../api/types";
import { createController, type Controller } from "../game/controller";
import { localRules } from "../game/rules";
import { resolveSeat } from "../game/seats";
import { mirrorWaiting } from "../game/waiting";
import { advice } from "../logic/api";
import { decisions, type Control, type ViewModel } from "../logic/decisions";
import type { State } from "../game/store";

export function DebugGame({ gameId }: { gameId: string }) {
  const [controller, setController] = useState<Controller | null>(null);

  useEffect(() => {
    let live: Controller | null = null;
    let unmirror = () => {};
    let gone = false;
    void resolveSeat(localStorage, gameId).then((seat) => {
      if (gone) return;
      live = createController({
        gameId,
        uid: seat.uid,
        aiUid: seat.aiUid,
        rules: localRules(localStorage),
        finger: () => matchMedia("(pointer: coarse)").matches,
      });
      unmirror = mirrorWaiting(live, document.body);
      live.start();
      setController(live);
    });
    return () => {
      gone = true;
      unmirror();
      live?.stop();
    };
  }, [gameId]);

  return controller ? <Board controller={controller} /> : <p>Opening...</p>;
}

/** The accessible name of a card: what it is and what state it is in. */
function cardName(card: Card, state: State): string {
  const attacking = state.combatDraft[card.id!] || state.board?.combat.attacks?.some((a) => a.attacker === card.id);
  return [
    card.name,
    card.power !== null && card.power !== undefined ? `${card.power}/${card.toughness}` : "",
    card.tapped ? "tapped" : "",
    card.summoning_sick && card.zone === "battlefield" ? "sick" : "",
    attacking ? "attacking" : "",
    state.pendingBlocker === card.id ? "blocking" : "",
  ]
    .filter(Boolean)
    .join(", ");
}

function Board({ controller }: { controller: Controller }) {
  const state = useSyncExternalStore(controller.subscribe, controller.getState);
  const board = controller.board();
  if (!board) return <p data-testid="connection">{state.connection}</p>;

  const zone = (title: string, testid: string, cards: Card[]) => (
    <p data-testid={testid}>
      {title} ({cards.length}):{" "}
      {cards.map((card) => (
        <button key={card.id} data-card-id={card.id} onClick={() => controller.tapCard(card.id!, { direct: true })}>
          {cardName(card, state)}
        </button>
      ))}
    </p>
  );
  const view = controller.asked();
  const question = controller.question();
  const declaring = question?.kind === "declare_attackers" || question?.kind === "declare_blockers";
  const mineDeclaring = declaring && question?.player === board.you;
  const proposal = board.you ? advice.currentAdvice(state.log.entries, board.you) : null;
  const winner = board.winner ? `${board.winner} wins` : board.drawn ? "draw" : "";

  return (
    <section>
      <p data-testid="connection">{state.connection}</p>
      <p data-testid="turn-info">
        turn {board.turn_number} {board.step}, active {board.active_player}, priority {board.priority_holder}
      </p>
      {winner && <p data-testid="result">{winner}</p>}
      {board.players.map((player) => (
        <p key={player.username}>
          <button onClick={() => controller.tapTarget(player.username)}>{player.username}</button> life {player.life},
          hand {player.hand_count}, library {player.library_count}
        </p>
      ))}
      {board.players.map((player) => (
        <div key={player.username}>
          {zone(
            `${player.username} battlefield`,
            `${player.username === board.you ? "my" : "opp"}-battlefield`,
            board.battlefield.filter((c) => c.controller === player.username),
          )}
          {zone(`${player.username} graveyard`, `graveyard-${player.username}`, board.graveyards[player.username] ?? [])}
        </div>
      ))}
      {zone("exile", "exile", board.exile)}
      {zone("hand", "my-hand", board.hands[board.you ?? ""] ?? [])}
      <p data-testid="stack-row">
        stack:{" "}
        {board.stack.map((object) => (
          <button key={object.id} onClick={() => controller.tapTarget(object.id!)}>
            {object.name}
          </button>
        ))}
      </p>

      {state.menu && (
        <div data-testid="menu">
          {state.menu.title}:{" "}
          {state.menu.items.map((item) => (
            <button key={item.key} disabled={item.disabled} onClick={() => controller.choose(item.key)}>
              {item.label}
              {item.sublabel ? ` (${item.sublabel})` : ""}
            </button>
          ))}
          <button onClick={controller.closeMenu}>Close</button>
        </div>
      )}
      <CastStrip controller={controller} state={state} />
      {state.ask && <Ask key={state.ask.cardId} controller={controller} ask={state.ask} />}

      {board.pregame && <Pregame controller={controller} state={state} />}
      {!board.pregame && view && <Question controller={controller} view={view} state={state} />}
      {!board.pregame && !view && question && !mineDeclaring && <p>Waiting for {question.player} to decide.</p>}

      {mineDeclaring && question.kind === "declare_attackers" && (
        <p>
          <button data-testid="attack-all" onClick={controller.attackAll}>
            All attack
          </button>
          <button data-testid="decision-confirm" onClick={() => controller.attack()}>
            {Object.keys(state.combatDraft).length ? "Attack" : "No attack"}
          </button>
        </p>
      )}
      {mineDeclaring && question.kind === "declare_blockers" && (
        <p>
          <button data-testid="decision-confirm" onClick={() => controller.block()}>
            {Object.keys(state.combatDraft).length ? "Block" : "No block"}
          </button>
        </p>
      )}

      <p>
        <button data-testid="pass" onClick={() => controller.pass()}>
          Pass
        </button>
        <button data-testid="advance" onClick={() => controller.advance()}>
          Advance
        </button>
        <button data-testid="concede" onClick={() => controller.concede()}>
          {state.concedeArmed ? "Concede: confirm" : "Concede"}
        </button>
        {proposal && advice.isFresh(proposal, state.log.entries) && (
          <button data-testid="advice-approve" onClick={() => controller.approveAdvice(proposal)}>
            Do it: {proposal.summary}
          </button>
        )}
      </p>
      <ul data-testid="toast">
        {state.notices.map((notice) => (
          <li key={notice.id}>{notice.text}</li>
        ))}
      </ul>
      <ol data-testid="log">
        {state.log.entries.slice(-10).map((entry) => (
          <li key={entry.seq}>
            {entry.seq} {entry.action}
          </li>
        ))}
      </ol>
    </section>
  );
}

function CastStrip({ controller, state }: { controller: Controller; state: State }) {
  const action = state.action;
  if (!action) return null;
  const { cast } = controller;
  const affordance = action.affordance;
  const modes = action.card.cast?.modes?.options ?? [];
  return (
    <div data-testid="casting-strip">
      {action.kind} {action.card.name} {action.error}
      {action.kind === "cast" &&
        modes.map((mode) => (
          <button key={mode.number} aria-pressed={action.modes.includes(mode.number)} onClick={() => cast.toggleMode(mode.number)}>
            mode {mode.number}: {mode.text}
          </button>
        ))}
      <label>
        X <input type="number" min={0} onBlur={(e) => e.target.value && cast.setX(Number(e.target.value))} />
      </label>
      {(affordance?.alternative_costs ?? []).map((cost) => (
        <button key={cost.index} disabled={!cost.available} onClick={() => cast.chooseAltCost(cost.index)}>
          alternative cost {cost.index}
        </button>
      ))}
      {action.slots.map((slot, i) => (
        <button key={i} onClick={() => cast.focusSlot(i)}>
          {slot.label}: {slot.targets.join(" ")}
        </button>
      ))}
      <button onClick={cast.done}>Cast</button>
      <button onClick={controller.cancel}>Cancel</button>
    </div>
  );
}

function Ask({ controller, ask }: { controller: Controller; ask: NonNullable<State["ask"]> }) {
  const [x, setX] = useState(ask.minimum);
  return (
    <p>
      X for {ask.name} <input type="number" min={ask.minimum} value={x} onChange={(e) => setX(Number(e.target.value))} />
      <button onClick={() => controller.special(ask.cardId, ask.keyword, x)}>Set X</button>
    </p>
  );
}

function Pregame({ controller, state }: { controller: Controller; state: State }) {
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

function Question({ controller, view, state }: { controller: Controller; view: ViewModel; state: State }) {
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
