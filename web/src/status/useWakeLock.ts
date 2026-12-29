import { useEffect } from "react";

type Lock = { release(): Promise<void> };
type Wake = { wakeLock?: { request(type: "screen"): Promise<Lock> } };

/** Keeps the screen on while the game is running and in sight. A browser drops
 * the lock when the page is left; WebKit refuses without a recent tap. */
export function useWakeLock(on: boolean) {
  useEffect(() => {
    const api = (navigator as unknown as Wake).wakeLock;
    if (!on || !api) return;
    let lock: Lock | null = null;
    let pending = false;
    let gone = false;
    const acquire = async () => {
      if (gone || lock || pending || document.visibilityState !== "visible") return;
      pending = true;
      try {
        const got = await api.request("screen");
        if (gone) await got.release();
        else lock = got;
      } catch {
        // no recent tap, or a low battery
      }
      pending = false;
    };
    const seen = () => {
      // a hidden page has lost it already
      if (document.visibilityState !== "visible") lock = null;
      else void acquire();
    };
    const tapped = () => void acquire();
    document.addEventListener("visibilitychange", seen);
    document.addEventListener("click", tapped, true);
    void acquire();
    return () => {
      gone = true;
      document.removeEventListener("visibilitychange", seen);
      document.removeEventListener("click", tapped, true);
      void lock?.release().catch(() => {});
    };
  }, [on]);
}
