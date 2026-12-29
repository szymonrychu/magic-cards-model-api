/** Watches the board's DOM and moves what changed. It holds no state of the
 * game, takes no input, and any press ends what is running. */
import { useEffect, useLayoutEffect, useRef } from "react";
import type { Board } from "../api/types";
import { gameFeed, type Feed } from "../events/stream";
import { locations, planMotion, type Spot } from "./plan";
import { settledRect } from "./rect";
import { createRunner, lastSeen } from "./run";
import { motionSetting } from "./setting";
import "./motion.css";

interface Shot {
  spots: Map<string, Spot>;
  elements: Map<string, Element>;
  board: Board;
  size: string;
}

const CARDS = ".zone [data-card-id], [data-stack-row]";

function look(root: HTMLElement, board: Board): Shot {
  const spots = new Map<string, Spot>();
  const elements = new Map<string, Element>();
  const table = root.querySelector(".table");
  for (const element of root.querySelectorAll<HTMLElement>(CARDS)) {
    const id = element.dataset.cardId!;
    if (!element.offsetWidth) continue;
    // a row of the stack is met at its picture, which is what flies
    const art = element.querySelector<HTMLElement>(".stack-art");
    const drawn = art?.offsetWidth ? art : element;
    const r = settledRect(drawn);
    const turned = element.classList.contains("is-tapped");
    const zone = element.closest<HTMLElement>(".zone")?.dataset.testid ?? "stack";
    const spot = { x: r.x + r.width / 2, y: r.y + r.height / 2, w: drawn.offsetWidth, h: drawn.offsetHeight, turned, zone };
    spots.set(id, spot);
    elements.set(id, drawn);
    lastSeen.set(drawn, spot);
  }
  return { spots, elements, board, size: `${innerWidth}x${innerHeight}x${(table as HTMLElement | null)?.offsetWidth}` };
}

export function MotionLayer({ board, feed = gameFeed }: { board: Board; feed?: Feed }) {
  const anchor = useRef<HTMLSpanElement>(null);
  const now = useRef(board);
  useLayoutEffect(() => {
    now.current = board;
  });

  useEffect(() => {
    const root = anchor.current!.closest<HTMLElement>(".game-page")!;
    const layer = document.createElement("div");
    layer.className = "motion-flight";
    layer.setAttribute("aria-hidden", "true");
    // inside the page, or it would be drawn over the page's own sheets
    root.appendChild(layer);
    const runner = createRunner(layer, root, () => now.current.you ?? "");
    let last: Shot | null = null;

    function check() {
      const shot = look(root, now.current);
      const before = last;
      if (!shot.spots.size && !before) return;
      last = shot;
      // a resized or turned window lays everything out anew: nothing flies
      if (!before || before.size !== shot.size) return runner.finish();
      const setting = motionSetting();
      const events = shot.board === before.board ? [] : feed.take();
      if (setting === "off") return;
      const moves = planMotion(before.spots, shot.spots, locations(before.board), locations(shot.board), events, shot.board.you ?? "");
      if (!moves.length) return;
      // a new action ends the running ones
      if (shot.board !== before.board) runner.finish();
      runner.run(moves, before.elements, shot.elements, setting);
    }

    const observer = new MutationObserver((records) => {
      const own = (node: Node) => !!(node as Element).closest?.(".motion-flight, .arrow-layer, .pass-status");
      if (records.some((r) => !own(r.target))) check();
    });
    observer.observe(root, { subtree: true, childList: true, attributes: true, attributeFilter: ["class", "style"] });
    const hurry = () => runner.finish();
    addEventListener("pointerdown", hurry, true);
    addEventListener("keydown", hurry, true);
    check();
    return () => {
      observer.disconnect();
      removeEventListener("pointerdown", hurry, true);
      removeEventListener("keydown", hurry, true);
      runner.finish();
      layer.remove();
    };
  }, [feed]);

  return <span ref={anchor} hidden />;
}
