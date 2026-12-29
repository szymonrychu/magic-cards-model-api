/** Shows the right widget for the question standing. Mount it once beside the
 * board: <QuestionHost controller={controller} />. The page passes
 * `questionMarks` to the board, so that pickable cards are marked, and
 * `mainGives`: its main button then gives the answer, and the window has no
 * confirm button of its own. */
import { useState, useSyncExternalStore } from "react";
import type { Board, Card, Question } from "../api/types";
import type { Controller } from "../game/controller";
import type { State } from "../game/store";
import { combat } from "../logic/combat";
import { control as seats } from "../logic/control";
import { decisions, type Control, type DecisionDraft, type ViewModel } from "../logic/decisions";
import { AlwaysAnswer } from "../passing/StackActions";
import "../passing/passing.css";
import { asItem } from "../viewers/CardViewers";
import { CardGrid } from "../viewers/CardGrid";
import type { Item } from "../viewers/model";
import { Frame } from "./Frame";
import { widgetFor, zoneOf, type Widget } from "./kinds";
import { LaneSorter, type Lane } from "./LaneSorter";
import { pickableIds } from "./marks";
import { sourceCard, useSourceText } from "./source";
import { DivideBody, NameBody, NumberBody, OptionsBody } from "./widgets";
import { confirmWords, nameOf, orderAnswer, promptLine, whyNot } from "./words";
import "./questions.css";

export function QuestionHost({ controller, mainGives = false }: { controller: Controller; mainGives?: boolean }) {
  const state = useSyncExternalStore(controller.subscribe, controller.getState);
  const board = controller.board();
  if (!board?.you || board.winner || board.drawn) return null;
  const question = board.pending_decision;
  if (question && seats.decisionIsMine(board, question)) {
    return <Asked key={question.generation ?? question.kind} controller={controller} state={state} board={board} question={question} mainGives={mainGives} />;
  }
  return board.pregame ? <Pregame controller={controller} state={state} board={board} mainGives={mainGives} /> : null;
}

interface AskedProps {
  controller: Controller;
  state: State;
  board: Board;
  question: Question;
  mainGives: boolean;
}

const TITLES: Record<string, string> = {
  declare_attackers: "Choose attackers",
  declare_blockers: "Choose blockers",
  order_triggers: "Order your triggers",
  mulligan: "Mulligan?",
};

/** A card the question offers, from its details, the board or its label. */
function itemOf(board: Board, question: Question, id: string): Item {
  const item = foundItem(board, question, id);
  const card = item.card;
  // a permanent is its controller's to lose, any other card its owner's
  const whose = card?.zone === "battlefield" || card?.zone === "stack" ? card.controller : card?.owner;
  return whose ? { ...item, mine: whose === board.you } : item;
}

function foundItem(board: Board, question: Question, id: string): Item {
  const detail = question.card_details?.find((c) => c.id === id) as (Card & { kind?: string; text?: string }) | undefined;
  if (detail && detail.kind !== "ability") return asItem(detail, id);
  const onBoard = [...board.battlefield, ...board.exile, ...Object.values(board.hands).flat(), ...Object.values(board.graveyards).flat()];
  const found = onBoard.find((c) => c.id === id);
  if (found) return asItem(found, id);
  if (detail) return { id, name: detail.name, text: detail.text };
  const at = question.cards?.indexOf(id) ?? -1;
  const name = board.stack.find((s) => s.id === id)?.name ?? (question.targets?.some((t) => t.id === id) ? nameOf(board, question, id) : "");
  return { id, name: name || question.card_labels?.[at] || id };
}

function Asked({ controller, state, board, question, mainGives }: AskedProps) {
  const widget = widgetFor(board, question);
  const source = useSourceText(board, question);
  const view = controller.asked();
  const draft = state.decisionDraft;
  const fold = controller.fold;
  const frame = {
    title: source?.name ?? TITLES[question.kind] ?? view?.title ?? question.kind,
    text: source?.text ?? "",
    named: source?.named,
    narrow: ["two-way", "number", "options", "divide"].includes(widget ?? "") && question.kind !== "choose_pile",
    prompt: question.kind === "order_triggers" ? "Put them in the order they should resolve." : promptLine(question),
    folded: state.folded,
    onFold: fold,
    beside: question.source_card_id,
    // a hand being judged stays in sight
    keep: question.kind === "mulligan" || question.kind === "opening_hand_action" ? (board.hands[board.you!] ?? []).map((c) => c.id!) : pickableIds(board),
  };

  if (widget === "combat") return <Combat controller={controller} state={state} board={board} question={question} mainGives={mainGives} frame={frame} />;
  if (!widget || !view) {
    return (
      <Frame {...frame} mode="bar" footer={null}>
        <p role="alert">This question ({question.kind}) cannot be answered here.</p>
      </Frame>
    );
  }

  const why = whyNot(question, view, draft);
  // a mulligan is not what a press should drift to
  const keeps = question.kind === "mulligan";
  const confirm = (answer?: Record<string, unknown>, words = confirmWords(board, question, view, draft), disabled = why !== null) => (
    <>
      {why && disabled && <span className="question-why">{why}</span>}
      {/* the main button gives the answer, except the one it must not drift to */}
      {(!mainGives || keeps) && (
        <button type="button" className={keeps ? undefined : "primary"} data-testid="decision-confirm" disabled={disabled} onClick={() => controller.decide(answer)}>
          {words}
        </button>
      )}
    </>
  );
  // "find nothing" and "choose none" are the confirm button while nothing is picked
  const none = !(draft.card_ids as string[] | undefined)?.length && ["choose_cards", "choose_players"].includes(question.kind);
  const second = view.secondary && !none && !(keeps && mainGives) && (
    <button type="button" className={keeps ? "primary" : undefined} data-testid="decision-secondary" onClick={() => controller.decide(view.secondary!.answer)}>
      {view.secondary.label}
    </button>
  );
  const footer = (
    <>
      {second}
      {confirm(undefined, none && view.secondary ? view.secondary.label : undefined)}
    </>
  );
  const control = view.controls[0];
  const body: Record<Widget, () => { mode: "bar" | "sheet"; children?: React.ReactNode; footer?: React.ReactNode }> = {
    "two-way": () => ({ mode: question.kind === "choose_pile" ? "sheet" : "bar", children: <TwoWayExtra board={board} question={question} draft={draft} /> }),
    number: () => ({ mode: "bar", children: <NumberBody control={control as Extract<Control, { type: "number" }>} setDraft={controller.setDraft} /> }),
    options: () => ({
      mode: control?.type === "options" && control.items.length <= 6 ? "bar" : "sheet",
      children:
        control?.type === "text" ? (
          <NameBody value={control.value} setDraft={controller.setDraft} />
        ) : (
          <OptionsBody question={question} control={control as Extract<Control, { type: "options" }>} setDraft={controller.setDraft} />
        ),
    }),
    picker: () => {
      const targets = question.kind === "choose_targets";
      const ids = targets ? (question.targets ?? []).map((t) => t.id) : (question.cards ?? []);
      return {
        mode: "sheet",
        children: (
          <CardGrid
            items={ids.map((id) => itemOf(board, question, id))}
            picked={(draft[targets ? "targets" : "card_ids"] as string[] | undefined) ?? []}
            onToggle={controller.pickForQuestion}
          />
        ),
      };
    },
    board: () => ({ mode: "bar", children: <BoardPick controller={controller} board={board} question={question} draft={draft} /> }),
    lane: () => {
      const lanes = sorter(controller, board, question, view, draft);
      return {
        mode: "sheet",
        children: <LaneSorter lanes={lanes.lanes} items={lanes.items} onMove={lanes.onMove} />,
        footer: lanes.answer ? confirm(lanes.answer, lanes.words, false) : footer,
      };
    },
    divide: () => ({ mode: "sheet", children: <DivideBody control={control as Extract<Control, { type: "damage" }>} setDraft={controller.setDraft} /> }),
    combat: () => ({ mode: "bar" }),
  };
  const shown = body[widget]();
  const always = question.kind === "may" && <AlwaysAnswer controller={controller} board={board} />;
  return (
    <Frame {...frame} mode={shown.mode} footer={shown.footer ?? footer}>
      {shown.children}
      {always}
    </Frame>
  );
}

/** What the lane sorter shows and, when the shown order is itself an answer,
 * that answer: no card has to be moved first. */
function sorter(controller: Controller, board: Board, question: Question, view: ViewModel, draft: DecisionDraft) {
  const items = new Map((question.cards ?? []).map((id) => [id, itemOf(board, question, id)]));
  const given = orderAnswer(question, draft);
  if (question.kind === "order_triggers") {
    const { order, answer, words } = given!;
    for (const [id, item] of items) {
      const detail = question.card_details?.find((c) => c.id === id) as { source_card_id?: string; text?: string } | undefined;
      const source = sourceCard(board, { ...question, source_card_id: detail?.source_card_id, source: item.name });
      items.set(id, { ...item, card: source ? asItem(source, id).card : undefined, text: detail?.text ?? item.text });
    }
    return {
      items,
      lanes: [{ key: "order", label: "Resolves first to last", ids: order }],
      onMove: (id: string, _lane: string, at: number) => controller.setDraft({ order: decisions.placeInList(order, id, at) }),
      answer,
      words,
    };
  }
  if (given) {
    const { order, answer, words } = given;
    return {
      items,
      lanes: [{ key: "order", label: "First to last", ids: order }],
      onMove: (id: string, _lane: string, at: number) => controller.setDraft({ card_ids: decisions.placeInList(order, id, at) }),
      answer,
      words,
    };
  }
  const split = view.controls[0] as Extract<Control, { type: "split" }>;
  const moved = (draft.moved as string[] | undefined) ?? [];
  const lanes: Lane[] = [
    { key: "kept", label: split.keptLabel, ids: split.order },
    { key: "moved", label: split.movedLabel, ids: moved },
  ];
  return {
    items,
    lanes,
    onMove: (id: string, lane: string, at: number) =>
      controller.setDraft(decisions.placeInSplit(moved, split.order, id, lane === "moved" ? "moved" : "kept", at)),
    answer: undefined,
    words: "",
  };
}

function TwoWayExtra({ board, question, draft }: { board: Board; question: Question; draft: DecisionDraft }) {
  if (question.kind === "choose_pile") {
    return (
      <>
        <h3>Pile one</h3>
        <CardGrid plain items={(question.cards ?? []).map((id) => itemOf(board, question, id))} />
      </>
    );
  }
  if (question.kind === "pay_mana") {
    const pins = (draft.pinned as Array<{ card_id: string }> | undefined) ?? [];
    return (
      <p>
        {pins.length
          ? `Paying with ${pins.map((p) => nameOf(board, question, p.card_id)).join(", ")}`
          : "Tap lands to choose what pays, or let the game choose."}
      </p>
    );
  }
  return null;
}

/** Targets or cards picked on the board. What has no card there is a button. */
function BoardPick({ controller, board, question, draft }: { controller: Controller; board: Board; question: Question; draft: DecisionDraft }) {
  const targets = question.kind === "choose_targets";
  const picked = (draft[targets ? "targets" : "card_ids"] as string[] | undefined) ?? [];
  const ids = targets ? (question.targets ?? []).map((t) => t.id) : (question.cards ?? []);
  const off = ids.filter((id) => !["battlefield", "hand"].includes(zoneOf(board, question, id) ?? ""));
  return (
    <>
      <p className="question-hint">Tap a marked card{off.length ? " or a button" : ""}.</p>
      {off.length > 0 && (
        <div className="options">
          {off.map((id) => (
            <button key={id} type="button" data-pick aria-pressed={picked.includes(id)} onClick={() => controller.pickForQuestion(id)}>
              {nameOf(board, question, id)}
            </button>
          ))}
        </div>
      )}
      {picked.length > 0 && (
        <ol className="picked">
          {picked.map((id) => (
            <li key={id}>
              <button type="button" aria-label={`Remove ${nameOf(board, question, id)}`} onClick={() => controller.pickForQuestion(id)}>
                {nameOf(board, question, id)} x
              </button>
            </li>
          ))}
        </ol>
      )}
    </>
  );
}

type FrameBase = Omit<Parameters<typeof Frame>[0], "mode" | "footer" | "children">;

/** One low strip: the count, which opens the list of who fights whom, All
 * attack and Show board. The arrows and frames show the rest. */
function Combat({ controller, state, board, question, frame, mainGives }: AskedProps & { frame: FrameBase }) {
  const [listed, setListed] = useState(false);
  const attacking = question.kind === "declare_attackers";
  const draft = Object.entries(state.combatDraft);
  const name = (id: string) => nameOf(board, question, id);
  const words = attacking
    ? draft.length ? `Attack with ${draft.length}` : "No attack"
    : draft.length ? `Block with ${draft.length}` : "No block";
  const count = state.pendingBlocker
    ? "Tap an attacker"
    : draft.length
      ? `${draft.length} ${attacking ? "attacking" : "blocking"}`
      : `Tap ${attacking ? "attackers" : "a blocker"}`;
  const remove = (from: string, to: string) => {
    if (attacking) void controller.tapCard(from);
    else {
      void controller.tapCard(from);
      void controller.tapCard(to);
    }
  };
  const candidates = attacking ? combat.attackCandidates(board) : combat.blockCandidates(board);
  return (
    <Frame
      {...frame}
      mode="bar"
      low
      footer={
        <>
          <button type="button" className="combat-count" aria-expanded={listed} disabled={!draft.length} onClick={() => setListed(!listed)}>
            {count}
          </button>
          {attacking && (
            <button type="button" data-testid="attack-all" disabled={!candidates.length} onClick={controller.attackAll}>
              All attack
            </button>
          )}
          {!mainGives && (
            <button type="button" className="primary" data-testid="decision-confirm" onClick={() => (attacking ? controller.attack() : controller.block())}>
              {words}
            </button>
          )}
        </>
      }
    >
      {listed && draft.length > 0 && (
        <ul className="picked">
          {draft.map(([from, to]) => (
            <li key={from}>
              <button type="button" aria-label={`Remove ${name(from)}`} onClick={() => remove(from, to)}>
                {name(from)} {attacking ? "attacks" : "blocks"} {name(to)} x
              </button>
            </li>
          ))}
        </ul>
      )}
    </Frame>
  );
}

/** Keeping or mulligan, and the actions a hand allows before the first turn. */
function Pregame({ controller, state, board, mainGives }: { controller: Controller; state: State; board: Board; mainGives: boolean }) {
  const you = board.you!;
  const pregame = board.pregame!;
  const hand = board.hands[you] ?? [];
  const deciding = pregame.step === "mulligan" && pregame.awaiting_mulligan.includes(you);
  const options = pregame.opening_hand_actor === you ? (pregame.opening_hand_options[you] ?? []) : [];
  if (!deciding && pregame.opening_hand_actor !== you) return null;
  const owed = deciding ? (pregame.cards_to_bottom?.[you] ?? 0) : 0;
  const bottom = (state.decisionDraft.bottom as string[] | undefined) ?? [];
  const frame = { folded: state.folded, onFold: controller.fold, mode: "sheet" as const, text: "" };
  if (!deciding) {
    return (
      <Frame
        {...frame}
        title="Before the game"
        prompt="Cards in your hand that act before the first turn."
        footer={
          !mainGives && (
            <button type="button" className="primary" data-testid="decision-secondary" onClick={() => controller.pregame.openingHandFinish()}>
              Done
            </button>
          )
        }
      >
        <div className="options">
          {options.map((o) => (
            <button key={o.card_id} type="button" data-pick onClick={() => controller.pregame.openingHandAction(o.card_id)}>
              {hand.find((c) => c.id === o.card_id)?.name}: {o.prompt}
            </button>
          ))}
        </div>
      </Frame>
    );
  }
  const short = owed - bottom.length;
  return (
    <Frame
      {...frame}
      title="Your opening hand"
      prompt={owed ? `Keep and put ${owed} on the bottom, or mulligan.` : "Keep this hand, or mulligan."}
      footer={
        <>
          <button type="button" data-testid="decision-secondary" disabled={!pregame.can_mulligan?.[you]} onClick={() => controller.pregame.mulligan(true)}>
            Mulligan
          </button>
          {short > 0 && <span className="question-why">Pick {short} for the bottom</span>}
          {!mainGives && (
            <button type="button" className="primary" data-testid="decision-confirm" disabled={short !== 0} onClick={() => controller.pregame.mulligan(false, bottom)}>
              {owed ? `Keep, ${owed} to the bottom` : `Keep ${hand.length} cards`}
            </button>
          )}
        </>
      }
    >
      <CardGrid
        plain
        items={hand.map((c) => asItem(c))}
        picked={bottom}
        onToggle={owed ? (id) => controller.setDraft({ bottom: decisions.toggleChoice(bottom, id, owed) }) : undefined}
      />
    </Frame>
  );
}
