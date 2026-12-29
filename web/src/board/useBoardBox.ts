import { useEffect, useState, type RefObject } from "react";
import type { Insets } from "./layout";

export interface BoardBox {
  width: number;
  height: number;
  safe: Insets;
}

/** The size of the board's own box and the safe areas inside it. `probe` is an
 * element padded by the four `env(safe-area-inset-*)`. */
export function useBoardBox(ref: RefObject<HTMLElement | null>, probe: RefObject<HTMLElement | null>): BoardBox | null {
  const [box, setBox] = useState<BoardBox | null>(null);
  useEffect(() => {
    const element = ref.current;
    if (!element) return;
    const read = () => {
      const style = probe.current && getComputedStyle(probe.current);
      const inset = (value: string | undefined) => Math.round(parseFloat(value ?? "") || 0);
      setBox({
        width: element.clientWidth,
        height: element.clientHeight,
        safe: {
          top: inset(style?.paddingTop),
          right: inset(style?.paddingRight),
          bottom: inset(style?.paddingBottom),
          left: inset(style?.paddingLeft),
        },
      });
    };
    const observer = new ResizeObserver(read);
    observer.observe(element);
    if (probe.current) observer.observe(probe.current);
    read();
    return () => observer.disconnect();
  }, [ref, probe]);
  return box;
}
