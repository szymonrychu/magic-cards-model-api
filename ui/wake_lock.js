// Keeps the screen on while a running game is open and visible. A browser
// drops the lock when the page is left, so it is asked for again on return. A
// refusal is silent.

export function mountWakeLock(doc, store, nav = globalThis.navigator) {
  if (!nav?.wakeLock) return;
  let wanted = false;
  let lock = null;
  const release = (held) => held?.release().catch(() => {});

  const sync = async () => {
    const app = store.get();
    const { state } = app;
    const now = Boolean(app.gameId && state && !state.winner && !state.drawn && !app.replay) && doc.visibilityState === "visible";
    if (now === wanted) return;
    wanted = now;
    if (!now) {
      release(lock);
      lock = null;
      return;
    }
    try {
      const got = await nav.wakeLock.request("screen");
      if (wanted && !lock) lock = got;
      else release(got);
    } catch {
      // refused, for instance on a low battery
    }
  };

  doc.addEventListener("visibilitychange", sync);
  store.subscribe(sync);
  sync();
}
