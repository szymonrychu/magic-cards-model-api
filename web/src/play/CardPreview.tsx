// The large card: what a long press or a resting mouse shows, with every state
// in words, the rules of its abilities and both faces.
import type { Board, Card } from "../api/types";
import { ruleFlags } from "../board/model";
import { Card as CardPicture, Eye } from "../cards/Card";
import { chips, SEEN_BY_OPPONENT } from "../cards/describe";
import type { CardView, GameView } from "../cards/types";

const faceArt = (name: string, face: string) =>
  `/api/card-art?name=${encodeURIComponent(name)}&size=large&face=${encodeURIComponent(face)}`;

/** `board` gives what the card does in it: combat, the Ring, what it holds in exile. */
export function CardPreview({ card, width, seen, board }: { card: Card; width: number; seen?: boolean; board?: Board }) {
  const view = card as unknown as CardView;
  const game = board as unknown as GameView | undefined;
  const flags = game ? ruleFlags(game)(view) : {};
  const blocked = (game?.combat?.attacks ?? []).filter((a) => a.blockers.includes(view.id)).map((a) => game!.battlefield.find((c) => c.id === a.attacker)?.name);
  // a face-down card shows its front to whoever the server told its name
  const hidden = !card.face_up && !card.card_name;
  const name = card.face_up ? card.name : (card.card_name ?? "Face-down card");
  const shown = card.face_up || hidden ? view : { ...view, face_up: true, name };
  const others = (card.faces ?? []).filter((face) => face.name !== card.name);
  const states = [
    card.zone,
    card.tapped && "tapped",
    !card.face_up && "face down",
    card.damage ? `${card.damage} damage` : "",
    card.power != null && `${card.power}/${card.toughness}`,
    flags.attacking && "attacking",
    flags.blocking && `blocking ${blocked.filter(Boolean).join(" and ")}`.trim(),
    card.attached_to && `attached to ${card.attached_to.name}`,
    ...chips(view, flags).map((chip) => chip.text),
    ...Object.entries(card.counters ?? {}).map(([kind, amount]) => amount && `${amount} ${kind} counter(s)`),
  ].filter(Boolean);
  return (
    <div className="preview" data-testid="card-preview">
      <div className="preview-pictures">
        <span className="preview-card" style={{ width, height: Math.round((width * 88) / 63) }}>
          <CardPicture
            card={{ ...shown, tapped: false }}
            width={width}
            height={Math.round((width * 88) / 63)}
            face="whole"
            size="large"
          />
        </span>
        {others.map((face) => (
          <img key={face.name} className="preview-face" width={width} src={faceArt(card.name, face.name)} alt="" />
        ))}
      </div>
      <div className="preview-words">
        <h2>{name}</h2>
        {seen && (
          <p className="preview-seen">
            <Eye /> {SEEN_BY_OPPONENT}
          </p>
        )}
        {!hidden && (
          <p className="preview-type">
            {card.type_line} {card.mana_cost}
          </p>
        )}
        <p className="preview-states" data-testid="preview-states">
          {states.join(", ")}
        </p>
        {!hidden && card.oracle_text && <p className="preview-text">{card.oracle_text}</p>}
        {(card.abilities ?? []).map((ability) => (
          <p key={ability.index} className="preview-text preview-ability">
            {ability.text}
          </p>
        ))}
        {others.map((face) => (
          <section key={face.name} data-testid="preview-face">
            <h3>{face.name}</h3>
            <p className="preview-type">
              {face.type_line} {face.mana_cost}
            </p>
            <p className="preview-text">{face.oracle_text}</p>
          </section>
        ))}
      </div>
    </div>
  );
}
