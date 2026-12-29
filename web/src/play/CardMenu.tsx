// The choice about one card, drawn over the board at the card. It moves nothing.
import { useLayoutEffect, useRef, useState } from "react";
import type { Menu } from "../game/store";

export function CardMenu({ menu, choose, close }: { menu: Menu; choose(key: string): void; close(): void }) {
  const ref = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState<{ left: number; top: number } | null>(null);
  useLayoutEffect(() => {
    const own = ref.current!.getBoundingClientRect();
    const card = document.querySelector(`[data-card-id="${CSS.escape(menu.cardId)}"]`)?.getBoundingClientRect();
    const x = card ? card.x + card.width / 2 - own.width / 2 : (innerWidth - own.width) / 2;
    // above the card when there is room, else below it, always on the screen
    const above = card ? card.y - own.height - 6 : (innerHeight - own.height) / 2;
    const y = above >= 6 || !card ? above : card.bottom + 6;
    const safe = getComputedStyle(document.querySelector(".safe-probe")!);
    const inset = (value: string) => (parseFloat(value) || 0) + 6;
    setAt({
      left: Math.max(inset(safe.paddingLeft), Math.min(x, innerWidth - own.width - inset(safe.paddingRight))),
      top: Math.max(inset(safe.paddingTop), Math.min(y, innerHeight - own.height - inset(safe.paddingBottom))),
    });
  }, [menu.cardId, menu.items]);
  return (
    <>
      <div className="backdrop backdrop-clear" onClick={close} />
      <div className="card-menu" ref={ref} role="menu" aria-label={menu.title} data-testid="menu-popup" style={at ?? { visibility: "hidden", left: 0, top: 0 }}>
        <p className="card-menu-title">{menu.title}</p>
        {menu.items.map((item) => (
          <button key={item.key} type="button" role="menuitem" data-key={item.key} disabled={item.disabled} onClick={() => choose(item.key)}>
            {item.label}
            {item.sublabel && <small>{item.sublabel}</small>}
          </button>
        ))}
        <button type="button" className="quiet" onClick={close}>
          Close
        </button>
      </div>
    </>
  );
}
