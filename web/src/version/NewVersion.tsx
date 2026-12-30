import { useEffect, useState } from "react";
import { config } from "../logic/api";
import "./version.css";

const EVERY_MS = 5 * 60_000;
const AWAY_KEY = "mcm.version.v1";
const SHOWN = "has-new-version";

/** A development build has no id to compare. */
const real = (id: string) => id !== "" && id !== "dev";

function putAway() {
  try {
    return localStorage.getItem(AWAY_KEY) ?? "";
  } catch {
    return "";
  }
}

/** One line when the server has another build than this page. It takes its own
 * room at the foot, under every window, and never reloads by itself. */
export function NewVersion({ buildId }: { buildId: string }) {
  const [found, setFound] = useState("");
  const [away, setAway] = useState(putAway);
  useEffect(() => {
    if (!real(buildId)) return;
    let gone = false;
    const look = () => {
      if (document.hidden) return;
      fetch(`${config.apiBase()}/health`, { cache: "no-store" })
        .then((response) => (response.ok ? (response.json() as Promise<{ build_id?: string }>) : null))
        .then((answer) => {
          if (!gone && answer) setFound(answer.build_id ?? "");
        })
        .catch(() => {});
    };
    look();
    const timer = setInterval(look, EVERY_MS);
    document.addEventListener("visibilitychange", look);
    return () => {
      gone = true;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", look);
    };
  }, [buildId]);
  const shown = real(found) && found !== buildId && found !== away;
  useEffect(() => {
    document.documentElement.classList.toggle(SHOWN, shown);
    return () => document.documentElement.classList.remove(SHOWN);
  }, [shown]);
  if (!shown) return null;
  const dismiss = () => {
    setAway(found);
    try {
      localStorage.setItem(AWAY_KEY, found);
    } catch {
      // no storage: away until the next load
    }
  };
  return (
    <div className="new-version" role="status" data-testid="new-version">
      <span>New version</span>
      <button type="button" onClick={() => location.reload()}>
        Reload
      </button>
      <button type="button" aria-label="Not now" onClick={dismiss}>
        x
      </button>
    </div>
  );
}
