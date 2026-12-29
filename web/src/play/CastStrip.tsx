// Everything one cast (or activation) needs, in rules order: face, alternative
// cost, modes, colour, X, targets, division, additional costs, mana. Only the
// steps this card has are drawn.
import { useEffect, useState, type ReactNode } from "react";
import type { Affordance, Board } from "../api/types";
import type { Controller } from "../game/controller";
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
  const range = actions.xRange(action, rows);
  const low = range?.[0] ?? 0;
  const [draft, setDraft] = useState(String(action.xValue ?? low));
  const set = () => controller.cast.setX(actions.clampX(Number(draft) || 0, range));
  const step = (by: number) => setDraft(String(actions.clampX(Math.max(0, (Number(draft) || 0) + by), range)));
  return (
    <Step name="x" label={range ? `X, ${low} to ${range[1] ?? "any"}` : "X"}>
      <Chip onClick={() => step(-1)}>-</Chip>
      <input
        type="number"
        inputMode="numeric"
        aria-label="X"
        data-testid="x-input"
        min={low}
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => e.key === "Enter" && set()}
      />
      <Chip onClick={() => step(1)}>+</Chip>
      <Chip on={action.xValue !== null && String(action.xValue) === draft} onClick={set}>
        Set X
      </Chip>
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
}

/** Whether the next thing to do is to pick on the board. */
export function picking(action: Action): boolean {
  if (action.kind === "crew" || action.kind === "station") return true;
  if (actions.needsX(action) && action.xValue === null) return false;
  if (!actions.modesReady(action)) return false;
  return action.slots.length > 0;
}

export function CastStrip({ controller, board, state, compact, open, onOpen, folded, onFold }: CastStripProps) {
  const action = state.action;
  // a division starts even, and again when its targets change
  const divided = action?.affordance?.division ? action.slots.flatMap((s) => s.targets) : [];
  const amount = action?.affordance?.division?.amount ?? 0;
  const split = `${amount}:${divided.join(" ")}`;
  useEffect(() => {
    divided.forEach((id, i) => {
      const share = Math.floor(amount / divided.length) + (i < amount % divided.length ? 1 : 0);
      void controller.cast.setShare(id, Math.max(1, share));
    });
    // only when the split itself changes, so that the player's own numbers stay
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [split]);
  if (!stripNeeded(action)) return null;
  const { cast } = controller;
  const card = action.card;
  const affordance = action.affordance;
  const names = namer(board, affordance);
  const rows = state.actionRows?.cardId === action.cardId ? state.actionRows.rows : [];
  const ability = action.abilityIndex === null ? null : (card.abilities ?? [])[action.abilityIndex];
  const face = actions.faceBeingCast(action);
  const faces = action.kind === "cast" ? (card.cast?.spell_faces ?? []) : [];
  const modes = action.kind === "cast" ? card.cast?.modes : null;
  const colors = ability ? mana.colorChoices(card, action.abilityIndex!) : [];
  const alternatives = (action.kind === "cast" && affordance?.alternative_costs) || [];
  const alternative = alternatives.find((a) => a.index === action.altCost);
  const costs = affordance?.object_costs;
  const additional = action.kind === "cast" ? actions.additionalCosts(card) : [];
  const division = affordance?.division;
  const targets = action.slots.flatMap((s) => s.targets);
  const active = actions.targetSlotIndex(action);
  const ready = actions.readyToFire({ ...action, done: true });
  const openSlot = !action.done && action.slots.some((s) => s.count === null || s.targets.length < s.count);
  const confirm = ready && (actions.needsExplicitFire(action, matchMedia("(pointer: coarse)").matches) || !!action.error || openSlot);
  const tapped = state.preview?.tapped as Array<{ card_id: string; name?: string }> | undefined;
  const short = compact && !open;
  // a mana ability is not kept priority over: it uses no stack
  const keeps = action.kind === "cast" || (ability && !ability.is_mana_ability);

  return (
    <section className={`strip${short ? " is-compact" : ""}`} data-testid="casting-strip" aria-label={`${actionVerb(action)} ${card.name}`}>
      <header className="strip-head">
        <span className="strip-title">
          <strong>
            {actionVerb(action)}: {face?.name ?? card.name}
          </strong>
          <span className="strip-cost">{ability ? ability.text : (face?.mana_cost ?? card.mana_cost)}</span>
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
          {confirm && (
            <button type="button" className="primary" data-testid="strip-confirm" onClick={() => cast.done()}>
              {openSlot && action.kind !== "cast" ? "Done" : actionVerb(action)}
            </button>
          )}
          {onFold && (
            <button type="button" className="quiet" data-testid="strip-fold" aria-expanded={!folded} onClick={() => onFold(!folded)}>
              {folded ? "Show cast" : "Show board"}
            </button>
          )}
          <button type="button" data-testid="strip-cancel" onClick={controller.cancel}>
            Cancel
          </button>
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
        {actions.needsX(action) && (!short || action.xValue === null) && (
          <XStep key={action.cardId} controller={controller} action={action} rows={rows} />
        )}
        {action.slots.map((slot, i) => {
          const candidates = i === active && affordance ? [...targeting.candidateIds(affordance, slot)] : [];
          const offered = candidates.filter((id) => !slot.targets.includes(id) && (!short || !onBoard(board, id)));
          return (
            <div key={i} className={`strip-step${i === active ? " is-active" : ""}`} data-step="targets" role="group" aria-label={slot.label}>
              <button type="button" className="strip-label" aria-pressed={i === active} onClick={() => cast.focusSlot(i)}>
                {slot.label}
                {i === active && !slot.targets.length ? ": choose" : ""}
              </button>
              {slot.targets.map((id) => (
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
          <Step name="division" label={`Divide ${division.amount} ${division.what}`}>
            {targets.map((id) => (
              <span key={id} className="stepper">
                {names(id)}
                <Chip onClick={() => cast.setShare(id, Math.max(1, (action.shares[id] ?? 1) - 1))}>-</Chip>
                <b data-testid={`share-${id}`}>{action.shares[id] ?? 0}</b>
                <Chip onClick={() => cast.setShare(id, (action.shares[id] ?? 0) + 1)}>+</Chip>
              </span>
            ))}
          </Step>
        )}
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
      </div>
      {action.error && (
        <p className="strip-error" data-testid="strip-error">
          {action.error}
        </p>
      )}
    </section>
  );
}
