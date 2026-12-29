// The board as text, driven through the controller. For tests and debugging;
// the real view replaces it.
import { useSyncExternalStore } from "react";
import type { Card } from "../api/types";
import type { Controller } from "../game/controller";
import { advice } from "../logic/api";
import { Ask, Pregame, Question } from "../play/PlainQuestions";
import { useGame } from "../play/useGame";
import type { State } from "../game/store";

export function DebugGame({ gameId }: { gameId: string }) {
  const controller = useGame(gameId)?.controller;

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
