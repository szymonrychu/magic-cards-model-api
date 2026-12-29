import { useEffect, useRef, useState, type ReactNode } from "react";
import type { Controller } from "../game/controller";
import { noticesOf } from "../notices/words";
import { knownOf } from "../status/zones";
import type { State } from "../game/store";
import { noticeCount } from "./Menu";
import { uiOf, type Ui } from "./ui";
import "./menu.css";

export function Panel({ title, close, testid, children }: { title: string; close(): void; testid: string; children: ReactNode }) {
  const latest = useRef(close);
  useEffect(() => {
    latest.current = close;
  });
  // Esc closes this and nothing under it, unless a card lies over it
  useEffect(() => {
    const down = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || document.querySelector(".big-preview")) return;
      event.stopImmediatePropagation();
      latest.current();
    };
    addEventListener("keydown", down, true);
    return () => removeEventListener("keydown", down, true);
  }, []);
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

export function Dialogs({ controller, state, ui, review }: { controller: Controller; state: State; ui: Ui; review: ReactNode }) {
  const close = () => uiOf(controller).set({ dialog: null });
  const board = state.board!;
  const notices = noticeCount(state);
  useEffect(() => {
    if (ui.dialog === "notices") uiOf(controller).set({ noticesSeen: notices });
  }, [controller, ui.dialog, notices]);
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
