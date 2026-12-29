import { useEffect, useState, type ReactNode } from "react";
import type { Board } from "../api/types";
import type { Controller } from "../game/controller";
import { config, http } from "../logic/api";
import { noticesOf } from "../notices/words";
import { knownOf } from "../status/zones";
import type { State } from "../game/store";
import { uiOf, type Ui } from "./ui";
import "./menu.css";

export function Panel({ title, close, testid, children }: { title: string; close(): void; testid: string; children: ReactNode }) {
  return (
    <>
      <div className="backdrop" onClick={close} />
      <div className="sheet f8-panel" role="dialog" aria-label={title} data-testid={testid}>
        <h2>{title}</h2>
        <div className="f8-body">{children}</div>
        <button type="button" onClick={close}>
          Close
        </button>
      </div>
    </>
  );
}

function Report({ controller, close }: { controller: Controller; close(): void }) {
  const [text, setText] = useState("");
  const send = async () => {
    close();
    const answer = await controller.report(text.trim());
    if (answer && answer.allowed !== false) controller.notify("report sent");
  };
  return (
    <Panel title="Report a problem" close={close} testid="report">
      <p>Recorded in this game's log, where the developers read it. Say what you expected and what happened.</p>
      <textarea rows={5} value={text} onChange={(e) => setText(e.target.value)} aria-label="What happened" />
      <button type="button" className="primary" data-testid="report-send" disabled={!text.trim()} onClick={() => void send()}>
        Send
      </button>
    </Panel>
  );
}

/** The player's own sideboard or starting list. At the join with F6 the lines
 * become its picture viewers. */
function Cards({ controller, board, which, close }: { controller: Controller; board: Board; which: "sideboard" | "decklist"; close(): void }) {
  const [lines, setLines] = useState<{ count: string; name?: string; head?: string }[] | null>(null);
  const [failed, setFailed] = useState(false);
  const you = board.you!;
  const gameId = board.game_id;
  useEffect(() => {
    const uid = controller.uid;
    const path = `${config.apiBase()}/games/${gameId}?include=${which === "sideboard" ? "contents" : "decklist"}`;
    http
      .api<Board>("GET", uid ? http.withUid(path, uid) : path)
      .then((read) => {
        if (which === "sideboard") {
          setLines((read.sideboard_contents?.[you] ?? []).map((e) => ({ count: String(e.count), name: e.card.name })));
        } else {
          setLines(
            (read.decklists?.[you] ?? "")
              .split("\n")
              .filter((line) => line.trim())
              .map((line) => {
                const [, count, name] = /^\s*(\d+)x?\s+(.+?)(?:\s+\([A-Z0-9]+\)\s+\S+)?\s*$/.exec(line) ?? [];
                return count ? { count, name } : { count: "", head: line.trim() };
              }),
          );
        }
      })
      .catch(() => setFailed(true));
  }, [controller, gameId, which, you]);
  return (
    <Panel title={which === "sideboard" ? "My sideboard" : "My decklist"} close={close} testid={which}>
      {failed && <p>It could not be read.</p>}
      {!failed && !lines && <p>Reading...</p>}
      {lines?.length === 0 && <p>{which === "sideboard" ? "Your sideboard is empty." : "No list was saved for this game."}</p>}
      <ul className="card-list">
        {lines?.map((line, i) => (
          <li key={i}>
            {line.name ? (
              <button type="button" onClick={() => uiOf(controller).set({ card: line.name! })}>
                {line.count} {line.name}
              </button>
            ) : (
              <strong>{line.head}</strong>
            )}
          </li>
        ))}
      </ul>
    </Panel>
  );
}

export function Dialogs({ controller, state, ui, review }: { controller: Controller; state: State; ui: Ui; review: ReactNode }) {
  const close = () => uiOf(controller).set({ dialog: null });
  const board = state.board!;
  if (ui.dialog === "seen") {
    const cards = knownOf(board).filter((k) => k.username === ui.seen?.username && k.zone === ui.seen.zone);
    return (
      <Panel title={`Seen in ${ui.seen?.username === board.you ? "your" : `${ui.seen?.username}'s`} ${ui.seen?.zone}`} close={close} testid="seen">
        <ul className="card-list">
          {cards.map((k, i) => (
            <li key={i}>
              <button type="button" onClick={() => uiOf(controller).set({ card: k.card.name })}>
                {k.card.name} - {k.label}
              </button>
            </li>
          ))}
        </ul>
      </Panel>
    );
  }
  if (ui.dialog === "report") return <Report controller={controller} close={close} />;
  if (ui.dialog === "sideboard" || ui.dialog === "decklist") return <Cards key={ui.dialog} controller={controller} board={board} which={ui.dialog} close={close} />;
  if (ui.dialog === "notices") {
    return (
      <Panel title="Notices" close={close} testid="notices">
        <p>What the engine could not read or only partly supports.</p>
        <ul className="notice-list">
          {noticesOf(state.log.entries).map((notice) => (
            <li key={notice.text}>
              {notice.text}
              {notice.times > 1 && <strong> x{notice.times}</strong>}
            </li>
          ))}
        </ul>
      </Panel>
    );
  }
  return ui.dialog === "review" ? (
    <Panel title="Review" close={close} testid="review">
      {review}
    </Panel>
  ) : null;
}
