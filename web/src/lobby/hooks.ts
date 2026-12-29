import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { DeckValidation, OwnDeck } from "../api/schema.gen";
import { bundledText, checkDeck, ownDeck, seatPairs } from "./api";

export function useScreenBox() {
  const read = () => ({ width: window.innerWidth, height: window.innerHeight });
  const [box, setBox] = useState(read);
  useEffect(() => {
    const update = () => setBox(read());
    window.addEventListener("resize", update);
    return () => window.removeEventListener("resize", update);
  }, []);
  return box;
}

/** No AI plays on this server, so no model is named for its games. */
export function usePractice() {
  const [practice, setPractice] = useState(false);
  useEffect(() => {
    seatPairs().then(
      (r) => setPractice(!!r.practice),
      () => undefined,
    );
  }, []);
  return practice;
}

export function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    if (!ref.current) return;
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(ref.current);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

/** The screen is the address's hash, so that Back leaves a screen, not the app. */
export type Screen = "home" | "decks" | "deck" | "match";

export function useScreen() {
  const read = (): Screen => {
    const hash = location.hash.slice(1);
    return hash === "decks" || hash === "deck" || hash === "match" ? hash : "home";
  };
  const [screen, setScreen] = useState(read);
  useEffect(() => {
    const update = () => setScreen(read());
    window.addEventListener("hashchange", update);
    return () => window.removeEventListener("hashchange", update);
  }, []);
  const go = useCallback((to: Screen) => {
    if (to === "home") {
      history.pushState(null, "", location.pathname + location.search);
      setScreen("home");
    } else location.hash = to;
  }, []);
  return [screen, go] as const;
}

/** Runs `back` when the browser brings the page back from its back cache, as it was left. */
export function useRestored(back: () => void) {
  const run = useRef(back);
  useEffect(() => {
    run.current = back;
  });
  useEffect(() => {
    const shown = (event: PageTransitionEvent) => {
      if (event.persisted) run.current();
    };
    window.addEventListener("pageshow", shown);
    return () => window.removeEventListener("pageshow", shown);
  }, []);
}

export function useOnline() {
  const [online, setOnline] = useState(navigator.onLine);
  useEffect(() => {
    const update = () => setOnline(navigator.onLine);
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
    };
  }, []);
  return online;
}

export type DeckText = { ref: string; text: string; own?: OwnDeck; error?: string };

/** The list behind a deck ref; `version` asks for it again after a save. */
export function useDeckText(ref: string | undefined, local: Record<string, string>, version = 0): DeckText | null {
  const kept = ref ? local[ref] : undefined;
  const stored = kept !== undefined;
  const [loaded, setLoaded] = useState<DeckText | null>(null);
  useEffect(() => {
    if (!ref || stored) return;
    let stale = false;
    const load = async (): Promise<DeckText> => {
      if (ref.startsWith("own:")) {
        const own = await ownDeck(ref.slice(4));
        return { ref, text: own.text ?? "", own };
      }
      return { ref, text: await bundledText(ref.slice("bundled:".length)) };
    };
    load()
      .catch((e: Error): DeckText => ({ ref, text: "", error: e.message }))
      .then((found) => {
        if (!stale) setLoaded(found);
      });
    return () => {
      stale = true;
    };
  }, [ref, stored, version]);
  if (stored) return { ref: ref!, text: kept };
  return loaded?.ref === ref ? loaded : null;
}

const checks = new Map<string, DeckValidation>();

/** The server's check of `text`, asked a moment after it stops changing. */
export function useCheck(text: string | undefined) {
  const [answer, setAnswer] = useState<{ text: string; check?: DeckValidation; error?: string } | null>(null);
  useEffect(() => {
    if (!text?.trim() || checks.has(text)) return;
    let stale = false;
    const timer = setTimeout(() => {
      checkDeck(text).then(
        (check) => {
          checks.set(text, check);
          if (!stale) setAnswer({ text, check });
        },
        (e: Error) => {
          if (!stale) setAnswer({ text, error: e.message });
        },
      );
    }, 400);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [text]);
  const current = answer && answer.text === text ? answer : null;
  return { check: (text && checks.get(text)) || current?.check, error: current?.error };
}
