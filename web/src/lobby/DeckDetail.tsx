import { useEffect, useState, type CSSProperties } from "react";
import { Card } from "../cards/Card";
import type { CardView } from "../cards/types";
import { cardFacts, changeDeck, copyDeck, createDeck, deleteDeck, type ApiError } from "./api";
import { useCheck, useDeckText, useWidth } from "./hooks";
import { parseDeck, PASTED, stacks, total, type DeckEntry, type Entry, type Facts, type Picks, type Side } from "./model";
import { Checks, Cover, Pips, Sure, Tag } from "./parts";

type Props = {
  deck: DeckEntry;
  pasted: string;
  picks: Picks;
  signedIn: boolean;
  onUse: (side: Side) => void;
  /** The decks changed; `ref` is the one to show next. */
  onChanged: (ref?: string) => Promise<void>;
  onForgetPasted: () => void;
  onPasted: (text: string) => void;
  fold: boolean;
};

export function DeckDetail({ deck, pasted, picks, signedIn, onUse, onChanged, onForgetPasted, onPasted, fold }: Props) {
  const [version, setVersion] = useState(0);
  const loaded = useDeckText(deck.ref, pasted, version);
  const [draft, setDraft] = useState<{ name?: string; text?: string }>({});
  const [editing, setEditing] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  const name = draft.name ?? deck.name;
  const text = draft.text ?? loaded?.text ?? "";
  const own = loaded?.own;
  const dirty = (draft.name !== undefined && draft.name !== deck.name) || (draft.text !== undefined && draft.text !== loaded?.text);
  const { check, error } = useCheck(text);
  const { main, side } = parseDeck(text);

  const run = (what: () => Promise<void>) => {
    setBusy(true);
    setMessage("");
    what()
      .catch((e: ApiError) => setMessage(e.message))
      .finally(() => setBusy(false));
  };

  const save = () =>
    run(async () => {
      await changeDeck(own!.id, name.trim(), text, own!.updated_at);
      await onChanged(deck.ref);
      setVersion((v) => v + 1);
      setDraft({});
      setEditing(false);
      setRenaming(false);
      setMessage("Saved.");
    });

  const copy = () =>
    run(async () => {
      const made = own ? await copyDeck(own.id) : await createDeck(`${deck.name.slice(0, 95)} copy`, text);
      await onChanged(`own:${made.id}`);
    });

  const remove = () =>
    run(async () => {
      // The route answers 204 with no body, which the shared client refuses.
      await deleteDeck(own!.id).catch((e: ApiError) => {
        if (!e.message.startsWith("HTTP 204")) throw e;
      });
      await onChanged();
    });

  return (
    <div className="lb-detail" data-testid="deck-detail">
      {message && (
        <p className="lb-note lb-warn" role="status">
          {message}
        </p>
      )}
      <div className="lb-row lb-head">
        <Cover deck={deck} className="lb-detail-cover" />
        <div className="lb-grow">
          {renaming ? (
            <input aria-label="Deck name" maxLength={100} value={name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
          ) : (
            <h2>{name}</h2>
          )}
          <div className="lb-row lb-wrap lb-small">
            <Pips colors={deck.colors} />
            {deck.type && <Tag>{deck.type}</Tag>}
            <Tag>
              {total(main)} + {total(side)}
            </Tag>
            <Tag>{deck.own ? "yours" : "bundled"}</Tag>
            {dirty && <span className="lb-unsaved">not saved</span>}
          </div>
        </div>
      </div>
      <div className="lb-row lb-wrap">
        <button type="button" className={picks.me === deck.ref ? "lb-picked" : ""} aria-pressed={picks.me === deck.ref} onClick={() => onUse("me")}>
          Use as my deck
        </button>
        <button type="button" className={picks.opp === deck.ref ? "lb-picked" : ""} aria-pressed={picks.opp === deck.ref} onClick={() => onUse("opp")}>
          Use for opponent
        </button>
      </div>
      <div className="lb-row lb-wrap">
        {own && (
          <>
            <button type="button" className="lb-go" disabled={busy || !dirty || !name.trim() || !text.trim()} onClick={save}>
              Save
            </button>
            <button type="button" aria-pressed={renaming} onClick={() => setRenaming(!renaming)}>
              Rename
            </button>
          </>
        )}
        {(own || deck.ref === PASTED) && (
          <button type="button" aria-pressed={editing} onClick={() => setEditing(!editing)}>
            {editing ? "Close list" : "Edit list"}
          </button>
        )}
        {signedIn && loaded && deck.ref !== PASTED && (
          <button type="button" disabled={busy} onClick={copy}>
            {own ? "Copy" : "Copy to my decks"}
          </button>
        )}
        {signedIn && deck.ref === PASTED && (
          <button
            type="button"
            disabled={busy || !text.trim()}
            onClick={() =>
              run(async () => {
                const made = await createDeck("Pasted deck", text);
                await onChanged(`own:${made.id}`);
              })
            }
          >
            Save as my deck
          </button>
        )}
        {own && <Sure label="Delete" sure="Delete it?" onSure={remove} />}
        {deck.ref === PASTED && <Sure label="Forget" sure="Forget it?" onSure={onForgetPasted} />}
      </div>
      {editing && (
        <textarea
          aria-label="Decklist, then a line Sideboard, then the sideboard"
          value={text}
          onChange={(e) => (deck.ref === PASTED ? onPasted(e.target.value) : setDraft({ ...draft, text: e.target.value }))}
        />
      )}
      {loaded?.error ? <p className="lb-note lb-err">{loaded.error}</p> : loaded && <Checks check={check} error={error} fold={fold} />}
      {loaded ? <Stacks main={main} side={side} /> : <p className="lb-mute">Loading the list...</p>}
    </div>
  );
}

function Stacks({ main, side }: { main: Entry[]; side: Entry[] }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [facts, setFacts] = useState<Record<string, Facts | null>>({});
  const [large, setLarge] = useState<string | null>(null);
  const names = [...new Set([...main, ...side].map((e) => e.name))].join("\n");

  useEffect(() => {
    let stale = false;
    const wanted = names ? names.split("\n") : [];
    void (async () => {
      for (let i = 0; i < wanted.length && !stale; i += 6) {
        const found = await Promise.all(wanted.slice(i, i + 6).map(async (n) => [n, await cardFacts(n)] as const));
        if (!stale) setFacts((now) => ({ ...now, ...Object.fromEntries(found) }));
      }
    })();
    return () => {
      stale = true;
    };
  }, [names]);

  const known = names.split("\n").every((n) => !n || n in facts);
  const { columns, curve } = stacks(main, facts);
  // at least 3 columns on a phone, 6 in a wide pane
  const cardWidth = Math.max(64, Math.min(200, Math.floor(width / (width < 700 ? 3.4 : 6.6))));
  const cardHeight = Math.round(cardWidth * 1.4);
  const step = Math.max(22, Math.round(cardHeight * 0.17));
  const most = Math.max(1, ...curve);

  const pile = (cards: Entry[]) => (
    <div className="lb-pile" style={{ width: cardWidth, height: cardHeight + step * (cards.length - 1) }}>
      {cards.map((entry, i) => {
        const card: CardView = {
          id: entry.name,
          name: entry.name,
          zone: "deck",
          tapped: false,
          face_up: true,
          type_line: facts[entry.name]?.type_line,
          image: facts[entry.name]?.image,
        };
        return (
          <div key={entry.name} className="lb-slot" style={{ top: i * step, "--w": `${cardWidth}px` } as CSSProperties}>
            <Card
              card={card}
              width={cardWidth}
              height={cardHeight}
              face="whole"
              flags={{ count: entry.count }}
              tucked={i < cards.length - 1}
              onActivate={() => setLarge(entry.name)}
            />
            <span className="lb-count">{entry.count}x</span>
          </div>
        );
      })}
    </div>
  );

  return (
    <div ref={ref} className="lb-stacks-box">
      {!known ? (
        <p className="lb-mute">Loading the cards...</p>
      ) : (
        <>
          <h3>Main deck by mana value ({total(main)})</h3>
          <div className="lb-row lb-wrap lb-stacks">
            {columns.map((column) => (
              <div key={column.title}>
                <p className="lb-mute lb-small">
                  {column.title} ({total(column.cards)})
                </p>
                {pile(column.cards)}
              </div>
            ))}
          </div>
          <h3>Sideboard ({total(side)} of 15)</h3>
          {side.length ? pile(side) : <p className="lb-mute">Empty.</p>}
          <h3>Curve, spells</h3>
          <div className="lb-curve">
            {curve.map((n, value) => (
              <div key={value}>
                <span className="lb-bar">
                  <i style={{ height: `${(n / most) * 100}%` }} />
                </span>
                <span className="lb-mute lb-small">{value === 5 ? "5+" : value}</span>
                <span className="lb-small">{n}</span>
              </div>
            ))}
          </div>
        </>
      )}
      {large && (
        <div className="lb-large" role="dialog" aria-modal="true" aria-label={large} onClick={() => setLarge(null)}>
          {facts[large]?.image ? <img src={facts[large].image} alt={large} /> : <p className="lb-note">{large}</p>}
          <button type="button" autoFocus onKeyDown={(e) => e.key === "Escape" && setLarge(null)}>
            Close
          </button>
        </div>
      )}
    </div>
  );
}
