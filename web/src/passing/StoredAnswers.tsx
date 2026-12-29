/** The automatic answers and yields of this game, each of them taken back with one tap. */
import type { ServerPassing } from "./server";

export function StoredAnswers({ passing }: { passing: ServerPassing }) {
  const { yields, auto_answers } = passing.settings();
  if (!yields.length && !auto_answers.length) return null;
  return (
    <div className="stored" data-testid="stored-answers">
      <h3>Automatic answers and yields</h3>
      <ul>
        {auto_answers.map((entry) => (
          <li key={JSON.stringify(entry)}>
            <span>
              <b>
                Always {entry.answer ? "yes" : "no"}: {String(entry.name)}
              </b>
              <small>{String(entry.prompt)}</small>
            </span>
            <button type="button" onClick={() => void passing.autoAnswer(entry, null)}>
              Take back
            </button>
          </li>
        ))}
        {yields.map((entry) => (
          <li key={JSON.stringify(entry)}>
            <span>
              <b>Yielding to {String(entry.name)}</b>
              <small>{String(entry.text ?? "")}</small>
            </span>
            <button type="button" onClick={() => void passing.takeBackYield(entry)}>
              Take back
            </button>
          </li>
        ))}
      </ul>
      <button type="button" data-testid="cancel-all" onClick={() => void passing.cancelAll()}>
        Cancel all
      </button>
    </div>
  );
}
