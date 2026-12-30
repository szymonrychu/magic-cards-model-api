import { useState } from "react";
import { buddyFailure } from "../buddy/model";
import type { Controller } from "../game/controller";
import type { State } from "../game/store";
import type { Settings } from "../passing/settings";
import { uiOf, type Dialog } from "./ui";
import { useSeats } from "./useSeats";
import "./menu.css";

const fullscreen = () => {
  // a refusal (no tap, a frame without the permission) is nothing to say
  const run = document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen({ navigationUI: "hide" });
  void Promise.resolve(run).catch(() => {});
};

/** What this part adds to the More list. */
export function MenuItems({
  controller,
  state,
  settings,
  close,
  logInList,
  decks,
  report,
}: {
  controller: Controller;
  state: State;
  settings: Settings;
  close(): void;
  logInList: boolean;
  decks?: (zone: "decklist" | "sideboard") => void;
  report: boolean;
}) {
  const seats = useSeats(controller);
  const [muted, setMuted] = useState(settings.muted);
  const ui = uiOf(controller);
  const open = (dialog: Dialog) => () => {
    close();
    ui.set({ dialog });
  };
  const notices = noticeCount(state);
  const seated = !!state.board?.you;
  // the page's own line has no room for a long one and takes no tap
  const failure = buddyFailure(state.log.entries, state.board?.you ?? "");
  return (
    <>
      {failure && <p data-testid="menu-buddy-off">Buddy is not running: {failure}</p>}
      {seats?.buddy && (
        <label>
          <input type="checkbox" data-testid="menu-mute" checked={muted} onChange={(e) => (setMuted(e.target.checked), settings.setMuted(e.target.checked))} />
          Mute buddy
        </label>
      )}
      {logInList && (
        <button type="button" data-testid="open-log" onClick={() => (close(), ui.set({ log: true }))}>
          Log
        </button>
      )}
      {logInList && notices > 0 && (
        <button type="button" data-testid="open-notices" onClick={open("notices")}>
          Notices ({notices})
        </button>
      )}
      {seated && decks && (
        <>
          <button type="button" data-testid="open-sideboard" onClick={() => (close(), decks("sideboard"))}>
            My sideboard
          </button>
          <button type="button" data-testid="open-decklist" onClick={() => (close(), decks("decklist"))}>
            My decklist
          </button>
        </>
      )}
      {seated && report && (
        <button type="button" data-testid="open-report" onClick={open("report")}>
          Report a problem
        </button>
      )}
      {document.fullscreenEnabled && (
        <button type="button" onClick={() => (close(), fullscreen())}>
          Fullscreen
        </button>
      )}
    </>
  );
}

/** Desktop: top right, concede, report and the lobby always in reach. */
export function Toolbar({ controller, state, more }: { controller: Controller; state: State; more(): void }) {
  const over = !!state.board?.winner || !!state.board?.drawn;
  const seated = !!state.board?.you;
  const armed = state.concedeArmed;
  return (
    <nav className="toolbar" aria-label="Game">
      {seated && !over && (
        <button type="button" className={armed ? "is-armed" : undefined} data-testid="toolbar-concede" onClick={() => void controller.concede()}>
          {armed ? "Confirm?" : "Concede"}
        </button>
      )}
      {seated && (
        <button type="button" data-testid="toolbar-report" onClick={() => uiOf(controller).set({ dialog: "report" })}>
          Report
        </button>
      )}
      <a href="/">Lobby</a>
      <button type="button" data-testid="menu" onClick={more}>
        Menu
      </button>
    </nav>
  );
}

export function noticeCount(state: State): number {
  return state.log.entries.reduce((sum, entry) => sum + ((entry.detail?.notices as unknown[] | undefined)?.length ?? 0), 0);
}
