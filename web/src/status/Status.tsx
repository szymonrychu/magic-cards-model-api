import { useEffect, useState, type ReactNode } from "react";
import type { Board } from "../api/types";
import type { Rect } from "../board/layout";
import type { Controller } from "../game/controller";
import type { State } from "../game/store";
import { Panel } from "../menu/Dialogs";
import { noticeCount } from "../menu/Menu";
import { uiOf } from "../menu/ui";
import { controlNotice, useAiStatus } from "./ai";
import { useWakeLock } from "./useWakeLock";
import { knownOf, withOtherZones } from "./zones";
import "./status.css";

/** True while the connection is lost, and "back" for a moment after. */
function useConnection(connection: string) {
  const lost = connection !== "ok" && connection !== "idle";
  const [was, setWas] = useState(false);
  const [back, setBack] = useState(false);
  if (lost !== was) {
    setWas(lost);
    setBack(!lost);
  }
  useEffect(() => {
    if (!back) return;
    const timer = setTimeout(() => setBack(false), 4000);
    return () => clearTimeout(timer);
  }, [back]);
  if (connection === "signed out") return "You are signed out.";
  if (lost) return "Connection lost - trying again.";
  return back ? "Connection is back." : null;
}

/** The banners and chips over the opponent's card backs; `children` (the
 * passing status) stacks with them. */
export function Status({ controller, board, state, area, compact, children }: { controller: Controller; board: Board; state: State; area: Rect; compact: boolean; children?: ReactNode }) {
  const connection = useConnection(state.connection);
  const control = controlNotice(board);
  const ai = useAiStatus(board.game_id, controller.aiUid, board);
  const [why, setWhy] = useState(false);
  useWakeLock(!board.winner && !board.drawn);
  const known = knownOf(board);
  const notices = noticeCount(state);
  const elsewhere = (withOtherZones(board).hands[board.you ?? ""] ?? []).slice(board.hands[board.you ?? ""]?.length ?? 0);
  return (
    <div className="status" style={{ left: area.x, top: area.y, width: area.w }}>
      {elsewhere.length > 0 && <style>{`${elsewhere.map((c) => `.game-page .hand [data-card-id="${c.id}"]`).join(",")}{outline:2px dashed #c9a7ff;outline-offset:-3px}`}</style>}
      {connection && (
        <p className={`banner${state.connection === "ok" ? " good" : " bad"}`} data-testid="connection" role="status">
          {connection}
        </p>
      )}
      {control && (
        <p className="banner control" data-testid="control-banner" role="status">
          {control}
        </p>
      )}
      {ai && (
        <div className={`banner ai${ai.bad ? " bad" : ""}`} data-testid="ai-status" role="status">
          <span>{ai.text}</span>
          {ai.passFor && (
            <button type="button" data-testid="pass-for-ai" onClick={() => void controller.passForAiSeat(ai.passFor!)}>
              Pass for {ai.passFor}
            </button>
          )}
          {ai.detail && ai.bad && (
            <button type="button" data-testid="ai-why" onClick={() => setWhy(true)}>
              {ai.byHand ? "Run it by hand" : "Why"}
            </button>
          )}
        </div>
      )}
      {children}
      {(known.length > 0 || (!compact && notices > 0)) && (
        <div className="chips">
          {known.length > 0 && (
            <details className="known" data-testid="known">
              <summary>Seen: {known.map((k) => k.card.name.split(",")[0]).join(", ")}</summary>
              <ul>
                {known.map((k, i) => (
                  <li key={i}>
                    <button type="button" onClick={() => uiOf(controller).set({ card: k.card.name })}>
                      {k.card.name} <small>{k.label}</small>
                    </button>
                  </li>
                ))}
              </ul>
            </details>
          )}
          {!compact && notices > 0 && (
            <button type="button" className="chip" data-testid="notices-chip" onClick={() => uiOf(controller).set({ dialog: "notices" })}>
              Notices ({notices})
            </button>
          )}
        </div>
      )}
      {why && ai?.detail && (
        <Panel title={ai.byHand ? "Run the AI seat yourself" : "What the AI seat reported"} close={() => setWhy(false)} testid="ai-detail">
          {ai.byHand && <p>No agent could be started from this server. Give this brief to one, from the API repo.</p>}
          <textarea rows={8} readOnly value={ai.detail} />
        </Panel>
      )}
    </div>
  );
}
