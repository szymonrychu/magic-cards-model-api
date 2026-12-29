import { createPortal } from "react-dom";
import type { Card } from "../api/types";
import { CardPreview } from "../play/CardPreview";
import { HeldPreview } from "../viewers/Zoom";
import "../viewers/viewers.css";

/** A card a sentence or a list names, large: the picture carries its words. It
 * stays up until the next tap, which only closes it. */
export function NamePreview({ name, close }: { name: string; close(): void }) {
  const image = `/api/card-art?name=${encodeURIComponent(name)}&size=large`;
  const card = { id: `named-${name}`, name, face_up: true, zone: "", image } as unknown as Card;
  return createPortal(
    <div className="zoom-layer" data-testid="name-preview">
      <HeldPreview onClose={close}>
        <CardPreview card={card} width={Math.min(320, innerWidth * 0.7, innerHeight * 0.6)} />
        <button type="button">Close</button>
      </HeldPreview>
    </div>,
    document.body,
  );
}
