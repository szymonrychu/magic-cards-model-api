/** Development only: each saved question on the board, `?kind=<kind>`. */
import { StrictMode, useSyncExternalStore } from "react";
import { createRoot } from "react-dom/client";
import type { Board as View } from "../api/types";
import { Board } from "../board/Board";
import type { GameView } from "../cards/types";
import { createController } from "../game/controller";
import { localRules } from "../game/rules";
import { questionMarks } from "./marks";
import { QuestionHost } from "./QuestionHost";
import "../style.css";

const payloads = import.meta.glob<{ default: View }>("./payloads/*.json", { eager: true });
const kind = new URLSearchParams(location.search).get("kind") ?? "may";
const saved = payloads[`./payloads/${kind}.json`].default;

const controller = createController({
  gameId: "fixture",
  uid: null,
  rules: localRules(null),
  source: (sink) => ({
    refresh: async () => {},
    start: () => void sink.board(sink.ticket(), saved),
    stop() {},
  }),
});
controller.start();

function Page() {
  const state = useSyncExternalStore(controller.subscribe, controller.getState);
  const board = controller.board()!;
  const marks = questionMarks(controller, state);
  return (
    <>
      <Board
        view={(marks?.view ?? board) as unknown as GameView}
        playable={marks?.playable}
        opened={marks?.opened}
        mainButton={marks?.main ?? { label: "Pass" }}
        onMain={marks?.main?.onMain}
        onCard={(id) => void controller.tapCard(id)}
      />
      <QuestionHost controller={controller} />
    </>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Page />
  </StrictMode>,
);
