import { useLayoutEffect, useRef, useState } from "react";
import type { Rect } from "../board/layout";
import type { Controller } from "../game/controller";
import type { Settings } from "../passing/settings";
import type { State } from "../game/store";
import { pressGuard } from "../game/press";
import { proposalOf } from "./model";
import { placeBubble, type Placement } from "./place";
import "./buddy.css";

const rectOf = (element: Element): Rect => {
  const r = element.getBoundingClientRect();
  return { x: r.left, y: r.top, w: r.width, h: r.height };
};

/** The card as the board or a hand shows it. */
const cardElement = (id: string) => document.querySelector(`.game-page [data-card-id="${id}"]`);

export function Buddy({ controller, state, settings }: { controller: Controller; state: State; settings: Settings }) {
  const key = `mcm.dismissed.${controller.gameId}`;
  const [dismissed, setDismissed] = useState(() => {
    try {
      return Number(localStorage.getItem(key)) || 0;
    } catch {
      return 0;
    }
  });
  const dismiss = (seq: number) => {
    setDismissed(seq);
    try {
      localStorage.setItem(key, String(seq));
    } catch {
      // for this page only
    }
  };
  const you = state.board?.you ?? "";
  const over = !!state.board?.winner || !!state.board?.drawn;
  const proposal = settings.muted() || over || !you ? null : proposalOf(state.log.entries, you, dismissed);
  const bubble = useRef<HTMLDivElement>(null);
  // "Do it" is for the proposal the finger went down on
  const [press] = useState(pressGuard);
  const held = state.busy > 0 || !!state.action || !!state.ask || controller.rules.running() !== null;
  const [placed, setPlaced] = useState<Placement | null>(null);

  // after every render: cards move when rows fill, and the window turns
  useLayoutEffect(() => {
    const node = bubble.current;
    if (!node) return;
    const measure = () => {
      // the board may not be drawn yet: the render that draws it measures again
      const main = document.querySelector('[data-testid="main-button"]');
      if (!main) return;
      const cards = (proposal?.cards ?? []).map(cardElement).filter((e): e is Element => !!e);
      // the arrow layer draws to the first of them that is on the board, in a hand or on the stack
      const spoken = proposal?.cards.find((id) => document.querySelector(`.game-page .zone [data-card-id="${id}"], .game-page [data-stack-row="${id}"]`));
      if (spoken) node.dataset.buddyArrow = spoken;
      else delete node.dataset.buddyArrow;
      const safe = getComputedStyle(document.querySelector(".game-page .safe-probe")!);
      const inset = (side: string) => parseFloat(safe.getPropertyValue(`padding-${side}`)) || 0;
      const x = inset("left") + 4;
      const y = inset("top") + 4;
      const bounds = { x, y, w: innerWidth - inset("right") - 4 - x, h: innerHeight - inset("bottom") - 4 - y };
      const next = placeBubble(
        rectOf(cards[0] ?? main),
        [rectOf(main), ...[...document.querySelectorAll('[data-testid="my-life"], [data-testid="opp-life"], [data-testid="pass-until"], .pass-status, .panel .pile, [data-testid="my-hand"] .card, [data-testid="opp-hand"] .card-back, [data-testid="opp-hand"] .known-card')].map(rectOf), ...cards.slice(1).map(rectOf)],
        { w: node.offsetWidth, h: node.offsetHeight },
        bounds,
      );
      setPlaced((now) => (now && now.x === next.x && now.y === next.y && now.tail === next.tail && now.at === next.at ? now : next));
    };
    measure();
    addEventListener("resize", measure);
    return () => removeEventListener("resize", measure);
  });

  if (!proposal) return null;
  return (
    <div
      key={proposal.seq}
      className={`buddy tail-${placed?.tail ?? "down"}`}
      data-testid="buddy"
      role="dialog"
      aria-label="Buddy suggests"
      ref={bubble}
      style={placed ? { left: placed.x, top: placed.y, ["--at" as string]: `${placed.at}px` } : { visibility: "hidden" }}
    >
      <div className="buddy-words">
        <strong>{proposal.summary || "A suggestion"}</strong>
        {proposal.validated === false && <p data-testid="buddy-unsure">Buddy is unsure about this play.</p>}
        {proposal.reason && <p>{proposal.reason}</p>}
      </div>
      <div className="buddy-actions">
        <button
          type="button"
          className="primary"
          disabled={held}
          onPointerDown={() => press.press(String(proposal.seq))}
          onPointerCancel={() => press.drop()}
          onClick={() => {
            if (press.accept(String(proposal.seq))) void controller.approveAdvice(proposal);
          }}
        >
          Do it
        </button>
        <button type="button" onClick={() => dismiss(proposal.seq)}>
          Dismiss
        </button>
      </div>
    </div>
  );
}
