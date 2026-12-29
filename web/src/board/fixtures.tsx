/** Development only: saved boards, `?board=<name>&face=tiles|cards`. */
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Card } from "../cards/Card";
import { pictureUrl } from "../cards/describe";
import type { CardView } from "../cards/types";
import { Board } from "./Board";
import { BOARDS, board, type BoardName } from "./fixtureData";
import { MAX_CARD, WHOLE_ASPECT } from "./layout";
import "../style.css";

function Preview({ card }: { card: CardView }) {
  return (
    <div className="preview" ref={fit}>
      <Card card={{ ...card, tapped: false }} face="whole" size="large" width={MAX_CARD} height={Math.round(MAX_CARD * WHOLE_ASPECT)} />
    </div>
  );
}

/** Scale the preview card into its slot. */
function fit(element: HTMLDivElement | null) {
  const slot = element?.parentElement;
  const card = element?.firstElementChild as HTMLElement | null;
  if (!element || !slot || !card) return;
  const width = Math.floor(Math.min(slot.clientWidth, slot.clientHeight / WHOLE_ASPECT, MAX_CARD));
  Object.assign(card.style, { width: `${width}px`, height: `${Math.round(width * WHOLE_ASPECT)}px`, position: "relative", fontSize: `${Math.max(8, Math.round(width * 0.11))}px` });
  element.dataset.picture = pictureUrl(board("normal").view.battlefield[0], "large") ?? "";
}

const query = new URLSearchParams(location.search);
const name = (BOARDS as readonly string[]).includes(query.get("board") ?? "") ? (query.get("board") as BoardName) : "crowded";
const face = query.get("face") === "tiles" ? "tile" : query.get("face") === "cards" ? "whole" : "auto";
const { view, playable } = board(name);
const shown = view.battlefield[0];

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Board
      view={view}
      playable={playable}
      face={face}
      stops={{ mine: ["precombat_main", "declare_attackers", "postcombat_main"], theirs: ["declare_attackers", "end_step"] }}
      mainButton={{ label: name === "combat" ? "To damage" : "To combat" }}
      slots={{ preview: <Preview card={shown} /> }}
    />
  </StrictMode>,
);
