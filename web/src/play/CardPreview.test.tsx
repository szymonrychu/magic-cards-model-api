// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, test } from "vitest";
import type { Board, Card } from "../api/types";
import { CardPreview } from "./CardPreview";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const card = (id: string, name: string, extra: object = {}) => ({ id, name, zone: "battlefield", face_up: true, tapped: false, ...extra }) as unknown as Card;

test("the large card says what the card is doing", async () => {
  const wall = card("w", "Wall");
  const bear = card("b", "Bear");
  const board = {
    players: [{ username: "me", marks: { ring_bearer_id: "w" } }],
    battlefield: [wall, bear],
    phased_out: [wall],
    exile: [card("x", "Gone", { zone: "exile", exile_pile: { linked_permanent_id: "w" } })],
    combat: { attacks: [{ attacker: "b", defender: "me", blockers: ["w"] }] },
  } as unknown as Board;
  const element = document.body.appendChild(document.createElement("div"));
  const root = createRoot(element);
  const states = async (of: Card) => {
    await act(async () => root.render(<CardPreview card={of} width={200} board={board} />));
    return element.querySelector("[data-testid=preview-states]")!.textContent;
  };
  expect(await states(wall)).toBe("battlefield, blocking Bear, Phased out, Ring-bearer, 1 exiled");
  expect(await states(bear)).toBe("battlefield, attacking");
  await act(async () => root.unmount());
});
