// Everything one cast (or activation) needs, in rules order: face, alternative
// cost, modes, colour, X, targets, division, additional costs, mana. Only the
// steps this card has are drawn.
import { useEffect, useState, type ReactNode } from "react";
import type { Affordance, Board } from "../api/types";
import { manaLimits } from "../board/mana";
import type { Controller } from "../game/controller";
import { control } from "../logic/control";
import { Decide } from "../questions/Decide";
import { alternativesFor, chosen, costsOf, groups, paid, printsCost } from "../game/costs";
import { actionVerb } from "../game/main";
import type { State } from "../game/store";
import { actions, type Action } from "../logic/actions";
import { mana } from "../logic/mana";
import { targeting } from "../logic/targeting";
import { findCard } from "./cards";

/** A cast that can fire by itself is never drawn. */
export function stripNeeded(action: Action | null): action is Action {
  if (!action) return false;
  if (action.kind === "crew" || action.kind === "station") return true;
  if (action.kind === "special") return !!action.error;
  return (
    actions.needsChoices(action.card, action.abilityIndex, action.spellFace) ||
    action.pinned.length > 0 ||
    costsOf(action).length > 0 ||
    (printsCost(action.card, action.abilityIndex) && !action.affordance) ||
    !!action.error
  );
}

/** Names of whatever a target or a payment may be. */
function namer(board: Board, affordance: Affordance | null) {
  return (id: string): string => {
    const candidate = affordance?.candidates.find((c) => c.id === id);
    const card = findCard(board, id);
    const name = card?.name ?? candidate?.name ?? board.stack.find((o) => o.id === id)?.name ?? id;
    const owner = card?.controller ?? candidate?.controller;
    return owner && owner !== board.you && card?.zone !== "hand" ? `${name} (${owner})` : name;
  };
}

/** Whether a candidate is something a tap on the board can reach. */
function onBoard(board: Board, id: string): boolean {
  return board.players.some((p) => p.username === id) || board.battlefield.some((c) => c.id === id);
}

function Chip({ on, onClick, children, disabled, id }: { on?: boolean; onClick(): void; children: ReactNode; disabled?: boolean; id?: string }) {
  return (
    <button type="button" className="chip-button" aria-pressed={!!on} disabled={disabled} data-pick={id} onClick={onClick}>
      {children}
    </button>
  );
}

function Step({ name, label, children }: { name: string; label: string; children: ReactNode }) {
  return (
    <div className="strip-step" data-step={name} role="group" aria-label={label}>
      <span className="strip-label">{label}</span>
      {children}
    </div>
  );
}

function XStep({ controller, action, rows }: { controller: Controller; action: Action; rows: unknown[] }) {
  const offered = actions.xRange(action, rows);
  // "-X" takes no more loyalty than there is
  const loyalty = action.abilityIndex === null ? null : action.card.abilities?.[action.abilityIndex]?.loyalty;
  const most = loyalty && loyalty.amount == null ? Number(action.card.counters?.loyalty ?? 0) : null;
  const range: [number, number | null] | null =
    most === null ? offered : [Math.min(offered?.[0] ?? 0, most), Math.min(offered?.[1] ?? most, most)];
  const low = range?.[0] ?? 0;
  const high = range?.[1] ?? null;
  // the field is the X: what it shows is what is cast
  const [draft, setDraft] = useState(String(action.xValue ?? low));
  const typed = draft === "" ? null : Math.trunc(Number(draft));
  const x = typed !== null && typed >= low && (high === null || typed <= high) ? typed : null;
  const { setX } = controller.cast;
  useEffect(() => {
    if (x !== controller.getState().action?.xValue) void setX(x);
    // only when the field changes, not with every new controller.cast
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [x]);
  const step = (by: number) => setDraft(String(actions.clampX(Math.max(0, (typed ?? low) + by), range)));
  return (
    <Step name="x" label={range ? `X, ${low} to ${high ?? "any"}` : "X"}>
      <Chip onClick={() => step(-1)}>-</Chip>
      <input
        type="number"
        inputMode="numeric"
        aria-label="X"
        data-testid="x-input"
        min={low}
        max={high ?? undefined}
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
      />
      <Chip onClick={() => step(1)}>+</Chip>
    </Step>
  );
}

function ObjectStep({ name, label, ids, chosen, names, toggle }: { name: string; label: string; ids: string[]; chosen: string[]; names(id: string): string; toggle(id: string): void }) {
  return (
    <Step name={name} label={label}>
      {ids.length ? (
        ids.map((id) => (
          <Chip key={id} id={id} on={chosen.includes(id)} onClick={() => toggle(id)}>
            {names(id)}
          </Chip>
        ))
      ) : (
        <span>nothing eligible right now</span>
      )}
    </Step>
  );
}

/** How much is divided now: X and the source's power follow the announcement.
 * Null where only the server can tell. */
export function divided(action: Action): number | null {
  const division = action.affordance?.division;
  if (!division) return null;
  if (division.amount == null && division.amount_from === "source_power") return Number(action.card.power ?? 0);
  return targeting.divisionTotal(division, action.xValue);
}

function CostSteps({ controller, board, action, names, onView }: { controller: Controller; board: Board; action: Action; names(id: string): string; onView?(player: string): void }) {
  const costs = costsOf(action);
  const me = board.you ?? "";
  const buried = new Set((board.graveyards[me] ?? []).map((c) => c.id!));
  const reachable = (id: string) => onBoard(board, id) || (board.hands[me] ?? []).some((c) => c.id === id);
  return (
    <>
      {groups(action).map(({ group, entries, orPay }) => (
        <div key={group} className="strip-cost-group">
          {entries.map((i, at) => {
            const cost = costs[i];
            const picked = chosen(action, i);
            // what lies on the board or in the hand is tapped there
            const offered = cost.candidates.map((c) => c.id).filter((id) => !picked.includes(id) && !buried.has(id) && !reachable(id));
            const count =
              cost.minimum === cost.maximum ? `${picked.length} of ${cost.maximum}` : `${picked.length}, ${cost.minimum} to ${cost.maximum}`;
            const words = cost.description.charAt(0).toUpperCase() + cost.description.slice(1);
            return (
              <div key={i} className={`strip-step${action.costFocus === i ? " is-active" : ""}`} data-step="cost" data-kind={cost.kind} role="group" aria-label={cost.description}>
                <button type="button" className="strip-label" aria-pressed={action.costFocus === i} onClick={() => controller.cast.focusCost(i)}>
                  {at ? "or " : ""}
                  {words} ({count})
                </button>
                {picked.map((id) => (
                  <Chip key={id} id={id} on onClick={() => controller.tapCard(id)}>
                    {names(id)} x
                  </Chip>
                ))}
                {cost.candidates.some((c) => buried.has(c.id)) && <Chip onClick={() => onView?.(me)}>Open graveyard</Chip>}
                {offered.map((id) => (
                  <Chip key={id} id={id} onClick={() => controller.tapCard(id)}>
                    {names(id)}
                  </Chip>
                ))}
                {!cost.candidates.length && <span className="strip-note">nothing can pay it</span>}
              </div>
            );
          })}
          {orPay && (
            <div className="strip-step" data-step="or-pay">
              <Chip on={action.orPay?.includes(group)} onClick={() => controller.cast.payInstead(group)}>
                or pay {orPay}
              </Chip>
            </div>
          )}
        </div>
      ))}
    </>
  );
}

export interface CastStripProps {
  controller: Controller;
  board: Board;
  state: State;
  /** Over the phase strip: only what the next tap on the board needs. */
  compact: boolean;
  /** Every step is shown although the cast is compact. */
  open: boolean;
  onOpen(open: boolean): void;
  /** Only the title and Cancel, to show what lies under an upright strip. */
  folded?: boolean;
  /** Absent where the strip covers nothing. */
  onFold?(folded: boolean): void;
  /** Opens a graveyard, where a cost may be paid from. */
  onView?(player: string): void;
}

/** Whether the next thing to do is to pick on the board. */
export function picking(action: Action): boolean {
  if (action.kind === "crew" || action.kind === "station") return true;
  if (actions.needsX(action) && action.xValue === null) return false;
  if (!actions.modesReady(action)) return false;
  return action.slots.some((s) => s.count === null || s.targets.length < s.count) || !paid(action);
}

export function CastStrip({ controller, board, state, compact, open, onOpen, folded, onFold, onView }: CastStripProps) {
  const action = state.action;
  // a division starts even, and again when its targets change
  const shared = action?.affordance?.division ? action.slots.flatMap((s) => s.targets) : [];
  const amount = action ? divided(action) : null;
  const split = `${amount}:${shared.join(" ")}`;
  useEffect(() => {
    shared.forEach((id, i) => {
      const share = Math.floor((amount ?? 0) / shared.length) + (i < (amount ?? 0) % shared.length ? 1 : 0);
      void controller.cast.setShare(id, Math.max(1, share));
    });
    // only when the split itself changes, so that the player's own numbers stay
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [split]);
  if (!stripNeeded(action)) return null;
  const { cast } = controller;
  const payer = action.kind === "special" ? board.you : control.actionPlayer(board, action.card);
  const pool = board.players.find((p) => p.username === payer)?.mana_pool;
  const limits = pool && (action.kind === "cast" || action.kind === "activate") ? manaLimits(pool) : [];
  // a question comes first: the main answer is then its window's
  const question = controller.question();
  const asked = !!question && control.decisionIsMine(board, question);
  const card = action.card;
  const affordance = action.affordance;
  const names = namer(board, affordance);
  const rows = state.actionRows?.cardId === action.cardId ? state.actionRows.rows : [];
  const ability = action.kind === "activate" ? (card.abilities ?? [])[action.abilityIndex!] : null;
  const face = actions.faceBeingCast(action);
  const faces = action.kind === "cast" ? (card.cast?.spell_faces ?? []) : [];
  const modes = action.kind === "cast" ? card.cast?.modes : null;
  const colors = ability ? mana.colorChoices(card, action.abilityIndex!) : [];
  const alternatives = action.kind === "cast" ? alternativesFor(card, affordance) : [];
  const alternative = alternatives.find((a) => a.index === action.altCost);
  const costs = affordance?.object_costs;
  const additional = action.kind === "cast" ? actions.additionalCosts(card) : [];
  const division = affordance?.division;
  const targets = action.slots.flatMap((s) => s.targets);
  const active = actions.targetSlotIndex(action);
  const tapped = state.preview?.tapped as Array<{ card_id: string; name?: string }> | undefined;
  const short = compact && !open;
  // a mana ability is not kept priority over: it uses no stack
  const keeps = action.kind === "cast" || action.kind === "cycle" || (ability && !ability.is_mana_ability);

  return (
    <section className={`strip${short ? " is-compact" : ""}`} data-testid="casting-strip" aria-label={`${actionVerb(action)} ${card.name}`}>
      <header className="strip-head">
        <span className="strip-title">
          <strong>
            {actionVerb(action)}: {face?.name ?? card.name}
          </strong>
          <span className="strip-cost">
            {action.kind === "cycle" ? short && costsOf(action)[0]?.description : ability ? ability.text : (face?.mana_cost ?? card.mana_cost)}
          </span>
        </span>
        <span className="strip-actions">
          {!short && keeps && (
            <label>
              <input
                type="checkbox"
                checked={action.holdPriority ?? controller.passing.keepPriority()}
                onChange={(e) => cast.holdPriority(e.target.checked)}
              />
              Keep priority
            </label>
          )}
          {compact && (
            <button type="button" className="quiet" aria-expanded={open} onClick={() => onOpen(!open)}>
              {open ? "Board" : "More"}
            </button>
          )}
          {onFold && (
            <button type="button" className="quiet" data-testid="strip-fold" aria-expanded={!folded} onClick={() => onFold(!folded)}>
              {folded ? "Show cast" : "Show board"}
            </button>
          )}
        </span>
      </header>
      <div className="strip-steps" hidden={folded}>
        {!short && faces.length > 1 && (
          <Step name="face" label="Face">
            {faces.map((f) => (
              <Chip key={f.name} on={(f.spell_face ?? null) === action.spellFace} onClick={() => cast.chooseFace(f.spell_face ?? null)}>
                {f.name} {f.mana_cost}
              </Chip>
            ))}
          </Step>
        )}
        {!short && alternatives.length > 0 && (
          <Step name="alternative" label="Alternative cost">
            {alternatives.map((a) => (
              <Chip
                key={a.index}
                on={action.altCost === a.index}
                disabled={!a.available}
                onClick={() => cast.chooseAltCost(action.altCost === a.index ? (null as unknown as number) : a.index)}
              >
                {a.keyword ?? a.source_name}: {a.description}
              </Chip>
            ))}
            {alternatives.map((a) =>
              a.available || !a.unavailable ? null : (
                <span key={a.index} className="strip-note strip-why">
                  {a.keyword ?? a.source_name}: {a.unavailable.replace(/ \(CR [^)]*\)/g, "")}
                </span>
              ),
            )}
          </Step>
        )}
        {!short && !!alternative?.requires && (
          <ObjectStep
            name="pitch"
            label={`Pay with ${alternative.requires}`}
            ids={(alternative.candidates ?? []).map((c) => c.id)}
            chosen={action.choosing}
            names={names}
            toggle={cast.togglePitch}
          />
        )}
        {!short && modes && (
          <Step
            name="modes"
            label={`${modes.instruction} (${modes.minimum === modes.maximum ? modes.minimum : `${modes.minimum}-${modes.maximum}`})`}
          >
            {modes.options.map((m) =>
              m.understood === false ? (
                <span key={m.number} className="strip-note">
                  {m.number}. {m.text} ({m.notice ?? "this mode cannot be read, so it cannot be chosen"})
                </span>
              ) : (
                <Chip key={m.number} on={action.modes.includes(m.number)} onClick={() => cast.toggleMode(m.number)}>
                  {m.number}. {m.text}
                </Chip>
              ),
            )}
          </Step>
        )}
        {!short && colors.length > 1 && (
          <Step name="colour" label="Which colour">
            {colors.map((c) => (
              <Chip key={c} on={action.color === c} onClick={() => cast.chooseColor(c)}>
                {c}
              </Chip>
            ))}
          </Step>
        )}
        {actions.needsX(action) && (
          <XStep key={action.cardId} controller={controller} action={action} rows={rows} />
        )}
        {action.slots.map((slot, i) => {
          const candidates = i === active && affordance ? [...targeting.candidateIds(affordance, slot)] : [];
          const offered = candidates.filter((id) => !slot.targets.includes(id) && (!short || !onBoard(board, id)));
          // where an amount is divided, its rows name the targets already
          if (division && slot.count !== null && slot.targets.length >= slot.count) return null;
          return (
            <div key={i} className={`strip-step${i === active ? " is-active" : ""}`} data-step="targets" role="group" aria-label={slot.label}>
              <button type="button" className="strip-label" aria-pressed={i === active} onClick={() => cast.focusSlot(i)}>
                {slot.label}
                {i === active && !slot.targets.length ? ": choose" : ""}
              </button>
              {!division && slot.targets.map((id) => (
                <Chip key={id} id={id} on onClick={() => cast.unfill(i, id)}>
                  {names(id)} x
                </Chip>
              ))}
              {offered.map((id) => (
                <Chip key={id} id={id} onClick={() => controller.tapTarget(id)}>
                  {names(id)}
                </Chip>
              ))}
            </div>
          );
        })}
        {!affordance && !ability && card.cast?.targeting?.targets_anything && <span>Reading the targets...</span>}
        {affordance?.understood === false && affordance.targets_anything && (
          <span className="strip-note">The targets cannot be read: tap them on the board. {action.freeTargets.map(names).join(", ")}</span>
        )}
        {division && targets.length > 0 && (
          <Step name="division" label={amount === null ? `Divide ${division.what}` : `Divide ${amount} ${division.what}`}>
            {targets.map((id) => (
              <span key={id} className="stepper">
                <span className="stepper-name">{names(id).replace(/ \(.*\)$/, "")}</span>
                <Chip onClick={() => cast.setShare(id, Math.max(1, (action.shares[id] ?? 1) - 1))}>-</Chip>
                <b data-testid={`share-${id}`}>{action.shares[id] ?? 0}</b>
                <Chip onClick={() => cast.setShare(id, (action.shares[id] ?? 0) + 1)}>+</Chip>
              </span>
            ))}
          </Step>
        )}
        <CostSteps controller={controller} board={board} action={action} names={names} onView={onView} />
        {!short && additional.length > 0 && (
          <Step name="additional" label="Additional cost, optional">
            {additional.map((option) => {
              if (!option.understood || !option.keyword) {
                return (
                  <span key={option.cost} className="strip-note">
                    {option.cost}: this engine cannot charge it
                  </span>
                );
              }
              const keyword = option.keyword;
              const times = actions.optionalCostTimes(action, keyword);
              const offer = actions.optionalCostOffer(action, rows, keyword);
              return (
                <span key={keyword} className="stepper">
                  {option.repeatable ? (
                    <>
                      {keyword} {option.cost}
                      <Chip onClick={() => cast.setOptionalCost(keyword, Math.max(0, times - 1))}>-</Chip>
                      <b>{times}</b>
                      <Chip onClick={() => cast.setOptionalCost(keyword, times + 1)}>+</Chip>
                    </>
                  ) : (
                    <Chip on={times > 0} onClick={() => cast.setOptionalCost(keyword, times ? 0 : 1)}>
                      {keyword}: {option.cost}
                    </Chip>
                  )}
                  {offer?.affordable === "no" && (
                    <span className="strip-note">
                      {keyword} not payable now: {offer.unaffordable_reason}
                    </span>
                  )}
                </span>
              );
            })}
          </Step>
        )}
        {!short &&
          (["convoke", "delve", "improvise"] as const).map((kind) => {
            const offer = action.kind === "cast" ? costs?.[kind] : null;
            const toggle = { convoke: cast.toggleConvoke, delve: cast.toggleDelve, improvise: cast.toggleImprovise }[kind];
            return (
              offer && (
                <ObjectStep
                  key={kind}
                  name={kind}
                  label={`${kind[0].toUpperCase()}${kind.slice(1)} (${action[kind].length})`}
                  ids={offer.candidates.map((c) => c.id)}
                  chosen={action[kind]}
                  names={names}
                  toggle={toggle}
                />
              )
            );
          })}
        {action.kind === "crew" && costs?.crew && (
          <ObjectStep
            name="crew"
            label={`Crew ${costs.crew.number}, power ${costs.crew.candidates.filter((c) => action.crewing.includes(c.id)).reduce((sum, c) => sum + (c.power ?? 0), 0)}`}
            ids={costs.crew.candidates.map((c) => c.id)}
            chosen={action.crewing}
            names={names}
            toggle={(id) => controller.tapTarget(id)}
          />
        )}
        {action.kind === "station" && costs?.station && (
          <ObjectStep
            name="station"
            label="Station: tap a creature"
            ids={costs.station.candidates.map((c) => c.id)}
            chosen={action.tapping ? [action.tapping] : []}
            names={names}
            toggle={(id) => controller.tapTarget(id)}
          />
        )}
        {!short && (tapped?.length || action.pinned.length > 0) ? (
          <Step name="mana" label="Mana (tap a land to pin it)">
            {action.pinned.map((pin) => (
              <Chip key={pin.card_id} on onClick={() => controller.tapCard(pin.card_id)}>
                pinned {names(pin.card_id)} {pin.color ?? ""} x
              </Chip>
            ))}
            {tapped?.length ? <span data-testid="mana-preview">will tap {tapped.map((t) => t.name ?? names(t.card_id)).join(", ")}</span> : null}
          </Step>
        ) : null}
        {limits.map((limit, i) => (
          <p key={i} className="strip-limit" data-testid="mana-limit-line">
            {limit.amounts.map(([colour, amount]) => `${amount} ${colour}`).join(", ")} limited: {limit.sentence}
          </p>
        ))}
      </div>
      {action.error && (
        <p className="strip-error" data-testid="strip-error">
          {action.error}
        </p>
      )}
      <footer className="strip-foot">
        <button type="button" data-testid="strip-cancel" onClick={controller.cancel}>
          Cancel
        </button>
        {(action.slots.length > 0 || action.freeTargets.length > 0 || (affordance?.understood === false && affordance.targets_anything)) && (
          <button type="button" data-testid="reset-targets" disabled={state.busy > 0 || !(targets.length || action.freeTargets.length)} onClick={cast.resetTargets}>
            Reset targets
          </button>
        )}
        {!asked && <Decide controller={controller} testid="strip-confirm" />}
      </footer>
    </section>
  );
}
