import { useEffect, useState, type CSSProperties } from "react";
import { Card } from "../cards/Card";
import type { CardView } from "../cards/types";
import { cardFacts, changeDeck, copyDeck, createDeck, deleteDeck, type ApiError } from "./api";
import { useCheck, useDeckText, useWidth } from "./hooks";
import { parseDeck, pastedSide, recordText, stacks, total, type DeckEntry, type Draft, type Entry, type Facts, type Picks, type Side, type Tally } from "./model";
import { Checks, Cover, Pips, Sure, Tag } from "./parts";

type Props = {
  deck: DeckEntry;
  /** The lists kept in this browser only, by deck ref. */
  local: Record<string, string>;
  picks: Picks;
  signedIn: boolean;
  won: Record<string, Tally> | null;
  onUse: (side: Side) => void;
  draft: Draft | undefined;
  onDraft: (ref: string, draft: Draft | null) => void;
  /** The decks changed; `ref` is the one to show next. */
  onChanged: (ref?: string) => Promise<void>;
  onForgetPasted: (side: Side) => void;
  onPasted: (side: Side, text: string) => void;
  fold: boolean;
};

export function DeckDetail({ deck, local, picks, signedIn, draft, onDraft, onUse, onChanged, onForgetPasted, onPasted, fold, won }: Props) {
  const [version, setVersion] = useState(0);
  const loaded = useDeckText(deck.ref, local, version);
  const [editing, setEditing] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  const name = draft?.name ?? deck.name;
  const text = draft?.text ?? loaded?.text ?? "";
  const own = loaded?.own;
  const paste = pastedSide(deck.ref);
  const dirty = !!draft;
  const edit = (change: { name?: string; text?: string }) => {
    if (!own) return;
    const next = { ...draft, ...change, base: draft?.base ?? own.updated_at };
    const same = (next.name ?? deck.name) === deck.name && (next.text ?? own.text ?? "") === (own.text ?? "");
    onDraft(deck.ref, same ? null : next);
  };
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
      await changeDeck(own!.id, name.trim(), text, draft?.base ?? own!.updated_at);
      await onChanged(deck.ref);
      onDraft(deck.ref, null);
      setVersion((v) => v + 1);
      setEditing(false);
      setRenaming(false);
      setMessage("Saved.");
    });

  const copy = () =>
    run(async () => {
      // of an unsaved deck, what is on the screen is copied
      const made = own && !dirty ? await copyDeck(own.id) : await createDeck(`${name.trim().slice(0, 95)} copy`, text);
      await onChanged(`own:${made.id}`);
      onDraft(deck.ref, null);
    });

  const remove = () =>
    run(async () => {
      // The route answers 204 with no body, which the shared client refuses.
      await deleteDeck(own!.id).catch((e: ApiError) => {
        if (!e.message.startsWith("HTTP 204")) throw e;
      });
      onDraft(deck.ref, null);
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
            <input aria-label="Deck name" maxLength={100} value={name} onChange={(e) => edit({ name: e.target.value })} />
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
          {won && deck.fingerprint && (
            <p className="lb-small" data-testid="deck-record">
              {recordText(won[deck.fingerprint], true)}
            </p>
          )}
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
        {(own || paste) && (
          <button type="button" aria-pressed={editing} onClick={() => setEditing(!editing)}>
            {editing ? "Close list" : "Edit list"}
          </button>
        )}
        {signedIn && loaded && !paste && (
          <button type="button" disabled={busy} onClick={copy}>
            {own ? "Copy" : "Copy to my decks"}
          </button>
        )}
        {signedIn && paste && (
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
        {own && dirty && (
          <Sure
            label="Undo changes"
            sure="Drop the changes?"
            onSure={() => {
              onDraft(deck.ref, null);
              setVersion((v) => v + 1);
            }}
          />
        )}
        {own && <Sure label="Delete" sure="Delete it?" onSure={remove} />}
        {paste && <Sure label="Forget" sure="Forget it?" onSure={() => onForgetPasted(paste)} />}
      </div>
      {editing && (
        <textarea
          aria-label="Decklist, then a line Sideboard, then the sideboard"
          value={text}
          onChange={(e) => (paste ? onPasted(paste, e.target.value) : edit({ text: e.target.value }))}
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
  // Beside the main deck when there is room: one more column for the sideboard.
  const beside = width >= 900;
  // the page's own font size, for the gaps between the piles
  const em = Math.min(28, Math.max(14, window.innerHeight * 0.0165));
  const count = Math.max(4, columns.length);
  const slots = beside ? count + 1 : width < 700 ? 3.4 : 6.6;
  const room = beside ? width - em * (1.5 + 0.6 * count) : width;
  // the tallest pile stays within most of the screen
  const rows = Math.max(1, side.length, ...columns.map((c) => c.cards.length));
  const tallest = (window.innerHeight * 0.7) / (1.4 * (1 + 0.17 * (rows - 1)));
  const fit = beside ? Math.min(room / slots, Math.max(width / 9, tallest)) : room / slots;
  const cardWidth = Math.max(64, Math.min(560, Math.floor(fit)));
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
          image: (cardWidth > 488 && facts[entry.name]?.large) || facts[entry.name]?.image,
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
        <div className={beside ? "lb-deck lb-beside" : "lb-deck"}>
          <section>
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
          </section>
          <section style={beside ? { width: Math.max(cardWidth, 10 * em) } : undefined}>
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
          </section>
        </div>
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
