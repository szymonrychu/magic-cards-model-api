import { useState } from "react";
import { createPortal } from "react-dom";
import type { Board } from "../api/types";
import type { Controller } from "../game/controller";
import { Panel } from "../menu/Dialogs";
import { badgeOf, useAiStatus } from "./ai";
import "./status.css";

/** The AI seat at the opponent's numbers; a tap says what it is and what can
 * be done about it. */
export function AiBadge({ controller, board }: { controller: Controller; board: Board }) {
  const ai = useAiStatus(board.game_id, controller.aiUid, board);
  const [open, setOpen] = useState(false);
  if (!ai) return null;
  return (
    <>
      <button type="button" className={`ai-badge${ai.bad ? " bad" : ""}`} data-testid="ai-status" aria-label={ai.text} onClick={() => setOpen(true)}>
        <span>{badgeOf(ai)}</span>
      </button>
      {/* outside the board, whose boxes would clip and cover it */}
      {open &&
        createPortal(
        <Panel title="Opponent" close={() => setOpen(false)} testid="ai-detail">
          <p data-testid="ai-text">{ai.text}</p>
          {ai.byHand && <p>No agent could be started from this server. Give this brief to one, from the API repo.</p>}
          {ai.detail && ai.bad && !ai.text.includes(ai.detail) && (
            <label className="ai-reason">
              What the AI seat reported
              <textarea rows={5} readOnly value={ai.detail} />
            </label>
          )}
          {ai.passFor && (
            <button type="button" className="primary" data-testid="pass-for-ai" onClick={() => (setOpen(false), void controller.passForAiSeat(ai.passFor!))}>
              Pass for {ai.passFor}
            </button>
          )}
        </Panel>,
          document.querySelector(".game-page")!,
        )}
    </>
  );
}
