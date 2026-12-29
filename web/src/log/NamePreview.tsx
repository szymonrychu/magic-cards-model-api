import type { Card } from "../api/types";
import { CardPreview } from "../play/CardPreview";

/** A card a sentence or a list names, large: the picture carries its words. At
 * the join with webui/gp-fixes this becomes its shared card preview. */
export function NamePreview({ name, close }: { name: string; close(): void }) {
  const image = `/api/card-art?name=${encodeURIComponent(name)}&size=large`;
  const card = { id: `named-${name}`, name, face_up: true, zone: "", image } as unknown as Card;
  return (
    <>
      <div className="backdrop backdrop-top" onClick={close} />
      <div className="big-preview over-all" data-testid="name-preview">
        <CardPreview card={card} width={Math.min(320, innerWidth * 0.7, innerHeight * 0.6)} />
        <button type="button" onClick={close}>
          Close
        </button>
      </div>
    </>
  );
}
