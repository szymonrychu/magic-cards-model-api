import { useEffect, useState } from "react";
import type { Controller } from "../game/controller";
import { config, http } from "../logic/api";

export type Seats = { ai: boolean; buddy: boolean };

/** Whether the game has an AI player and our buddy; null until read. */
export function useSeats(controller: Controller): Seats | null {
  const [seats, setSeats] = useState<Seats | null>(null);
  const { gameId, uid } = controller;
  useEffect(() => {
    let live = true;
    const path = `${config.lobbyBase()}/games/${gameId}/seats`;
    http
      .api<{ seats: { role?: string; agent?: unknown }[] }>("GET", uid ? http.withUid(path, uid) : path)
      .then(({ seats: rows }) => {
        if (live) setSeats({ ai: rows.some((s) => s.role !== "advisor" && !!s.agent), buddy: rows.some((s) => s.role === "advisor") });
      })
      .catch(() => {});
    return () => void (live = false);
  }, [gameId, uid]);
  return seats;
}
