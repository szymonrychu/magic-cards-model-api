import { useEffect, useState } from "react";

/** What to say while the connection is lost, and for a moment after. */
export function useConnection(connection: string): string | undefined {
  const lost = connection !== "ok" && connection !== "idle";
  const [was, setWas] = useState(false);
  const [back, setBack] = useState(false);
  if (lost !== was) {
    setWas(lost);
    setBack(!lost);
  }
  useEffect(() => {
    if (!back) return;
    const timer = setTimeout(() => setBack(false), 4000);
    return () => clearTimeout(timer);
  }, [back]);
  if (connection === "signed out") return "Signed out";
  if (lost) return "Connection lost";
  return back ? "Back online" : undefined;
}
