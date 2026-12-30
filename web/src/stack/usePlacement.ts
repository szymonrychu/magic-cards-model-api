/** Puts the stack panel where `choosePlace` says, and again whenever the board,
 * a question or the window changes. */
import { useEffect, useLayoutEffect, useRef, type RefObject } from "react";
import { choosePlace, type PanelForm } from "./place";

export function usePlacement(ref: RefObject<HTMLElement | null>, clear: string[], opened: boolean, folded: boolean) {
  const input = useRef({ clear, opened, folded });
  const run = useRef(() => {});

  useLayoutEffect(() => {
    input.current = { clear, opened, folded };
    run.current();
  });

  useEffect(() => {
    let frame = 0;
    let watched = false;

    function place() {
      const panel = ref.current;
      const root = panel?.closest<HTMLElement>(".game-page");
      const slot = panel?.closest<HTMLElement>("[data-slot=stack]");
      if (!panel || !root || !slot) return;
      const { clear, opened, folded } = input.current;
      const area = slot.getBoundingClientRect();
      // upright boards float the panel over the opponent's rows; lying ones give it a rail
      const floating = !!root.querySelector(".table.form-phone-portrait, .table.form-desk-portrait");
      const lands = root.querySelector("[data-testid=opp-lands]")?.getBoundingClientRect();
      const creatures = root.querySelector("[data-testid=opp-creatures]")?.getBoundingClientRect();
      const width = area.width;
      const rects = [...root.querySelectorAll(".dock > *, .question-layer .question")].map((e) => e.getBoundingClientRect()).filter((r) => r.height);
      // a panel the player opened covers cards if it must
      if (floating && !opened) {
        const buddy = root.querySelector<HTMLElement>("[data-buddy-arrow]")?.dataset.buddyArrow;
        for (const id of buddy ? [...clear, buddy] : clear) {
          const card = root.querySelector(`.zone [data-card-id="${CSS.escape(id)}"]`);
          if (card) rects.push(card.getBoundingClientRect());
        }
      }
      const room = {
        xs: floating && lands ? [area.left, lands.left, Math.round(lands.left + (lands.width - width) / 2)] : [area.left],
        width,
        top: floating && lands ? lands.top : area.top,
        bottom: floating && creatures ? creatures.bottom : area.bottom,
        clear: rects,
      };
      const measure = (form: PanelForm) => {
        panel.dataset.form = form;
        const list = panel.querySelector("ol");
        return { form, natural: Math.ceil(panel.offsetHeight + (list ? list.scrollHeight - list.clientHeight : 0)) };
      };
      const forms = folded ? [measure("full")] : (opened ? (["full"] as const) : (["full", "short", "head"] as const)).map(measure);
      const spot = choosePlace(room, forms);
      panel.dataset.form = spot.form;
      const style = {
        position: "fixed",
        left: `${Math.round(spot.x)}px`,
        top: `${Math.round(spot.y)}px`,
        width: `${Math.round(width)}px`,
        maxHeight: `${Math.floor(opened ? room.bottom - spot.y : spot.height)}px`,
      } as const;
      for (const key of Object.keys(style) as (keyof typeof style)[]) {
        if (panel.style[key] !== style[key]) panel.style[key] = style[key];
      }
    }

    const schedule = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(place);
    };
    const observer = new MutationObserver((records) => {
      const own = (node: Node) => ref.current?.contains(node) || !!(node as Element).closest?.(".arrow-layer, .pass-status");
      if (records.some((r) => !own(r.target))) schedule();
    });
    run.current = () => {
      place();
      const root = ref.current?.closest(".game-page");
      if (root && !watched) {
        watched = true;
        observer.observe(root, { subtree: true, childList: true, attributes: true, attributeFilter: ["style", "class", "data-buddy-arrow"] });
      }
    };
    run.current();
    // the board may lay itself out after this
    schedule();
    addEventListener("resize", schedule);
    return () => {
      observer.disconnect();
      removeEventListener("resize", schedule);
      cancelAnimationFrame(frame);
      run.current = () => {};
    };
  }, [ref]);
}
