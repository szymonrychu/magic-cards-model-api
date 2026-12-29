import { createContext, useContext, useEffect, useState } from "react";
import type { Size } from "./fit";

/** The room the window around gives its cards, the preferred one first. */
export const FitBoxes = createContext<Size[] | null>(null);

function measure() {
  const [w, h] = typeof innerWidth === "number" ? [innerWidth, innerHeight] : [1280, 720];
  const phone = Math.min(w, h) < 500;
  const max = phone ? 90 : Math.round(Math.max(90, Math.min(170, h * 0.17, w * 0.11)));
  return { phone, min: phone ? 56 : 90, max, ratio: phone ? 1.25 : 88 / 63, view: { w: w * 0.96 - 28, h: h * 0.96 - 90 } };
}

/** What cards may measure here, and the room when no window says. */
export function useCardRoom() {
  const given = useContext(FitBoxes);
  const [now, setNow] = useState(measure);
  useEffect(() => {
    const on = () => setNow(measure());
    addEventListener("resize", on);
    return () => removeEventListener("resize", on);
  }, []);
  return { ...now, boxes: given ?? [now.view] };
}
