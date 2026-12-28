// Keeps the screen on while a running game is open and visible. A browser
// drops the lock when the page is left, so it is asked for again on return. A
// refusal is silent; WebKit refuses without a recent tap, so a tap asks again.

export function mountWakeLock(doc, store, nav = globalThis.navigator) {
  if (!nav?.wakeLock) return;
  let wanted = false;
  let lock = null;
  let pending = false;
  const release = (held) => held?.release().catch(() => {});

  const acquire = async () => {
    if (!wanted || lock || pending) return;
    pending = true;
    try {
      const got = await nav.wakeLock.request("screen");
      if (wanted) lock = got;
      else release(got);
    } catch {
      // refused: no recent tap, or a low battery
    }
    pending = false;
  };

  const sync = () => {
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
    acquire();
  };

  doc.addEventListener("visibilitychange", sync);
  // Capture phase: a handler that stops the click must not hide it from here.
  doc.addEventListener("click", acquire, true);
  store.subscribe(sync);
  sync();
}
