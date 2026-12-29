import { useState } from "react";
import { COLOR_NAMES, Checks, Pips } from "./parts";
import { useCheck } from "./hooks";
import { filterDecks, recordText, type DeckEntry, type DeckFilter, type Picks, type Side, type Tally } from "./model";

type Props = {
  decks: DeckEntry[];
  side: Side;
  onSide: (side: Side) => void;
  picks: Picks;
  current: string | undefined;
  /** Own decks with changes not saved yet. */
  unsaved: string[];
  onPick: (ref: string) => void;
  /** Saves the pasted list on the server; null without a login. */
  onSave: ((name: string, text: string) => Promise<void>) | null;
  onUse: (text: string) => void;
  signedOut: boolean;
  pasted: string;
  fold: boolean;
  /** Each deck's record by name; null without a login. */
  won: Record<string, Tally> | null;
};

const COLUMNS = [
  ["name", "Deck"],
  ["color", "Colours"],
  ["type", "Type"],
] as const;

export function DeckPicker({ decks, side, onSide, picks, current, unsaved, onPick, onSave, onUse, signedOut, pasted, fold, won }: Props) {
  const [filter, setFilter] = useState<DeckFilter>({ search: "", color: "", type: "", sort: "name", up: true });
  const [pasting, setPasting] = useState(false);
  const shown = filterDecks(decks, filter, won ?? {});
  const columns = won ? [...COLUMNS, ["won", "Won"] as const] : COLUMNS;
  const types = [...new Set(decks.map((d) => d.type).filter((t): t is string => !!t))].sort();
  return (
    <section className="lb-picker" aria-label="Decks">
      <div className="lb-row lb-sides" role="group" aria-label="Choose a deck for">
        {(["me", "opp"] as const).map((s) => (
          <button key={s} type="button" aria-pressed={side === s} className="lb-grow" onClick={() => onSide(s)}>
            {s === "me" ? "For: my deck" : "For: opponent"}
          </button>
        ))}
      </div>
      <input
        type="search"
        aria-label="Search decks"
        placeholder={`Search ${decks.length} decks`}
        value={filter.search}
        onChange={(e) => setFilter({ ...filter, search: e.target.value })}
      />
      <div className="lb-row lb-wrap">
        {Object.keys(COLOR_NAMES).map((c) => (
          <button
            key={c}
            type="button"
            className="lb-chip"
            aria-label={COLOR_NAMES[c]}
            aria-pressed={filter.color === c}
            onClick={() => setFilter({ ...filter, color: filter.color === c ? "" : c })}
          >
            <i className={`lb-pip lb-${c}`}>{c}</i>
          </button>
        ))}
        {types.length > 0 && (
          <select className="lb-grow" aria-label="Type" value={filter.type} onChange={(e) => setFilter({ ...filter, type: e.target.value })}>
            <option value="">All types</option>
            {types.map((t) => (
              <option key={t}>{t}</option>
            ))}
          </select>
        )}
      </div>
      <div className="lb-scroll lb-table">
        <table className={won ? "lb-with-won" : ""}>
          <thead>
            <tr>
              {columns.map(([key, label]) => (
                <th key={key} aria-sort={filter.sort === key ? (filter.up ? "ascending" : "descending") : undefined}>
                  <button type="button" onClick={() => setFilter({ ...filter, sort: key, up: filter.sort !== key || !filter.up })}>
                    {label}
                    {filter.sort === key && <i aria-hidden="true" className={filter.up ? "lb-up" : "lb-down"} />}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((deck) => (
              <tr key={deck.ref} className={deck.ref === current ? "lb-on" : ""}>
                <td>
                  <button type="button" data-testid={`deck-${deck.ref}`} aria-current={deck.ref === current} onClick={() => onPick(deck.ref)}>
                    <span>{deck.name}</span>
                    {deck.own && <span className="lb-mute lb-small"> yours</span>}
                    {unsaved.includes(deck.ref) && <span className="lb-small lb-unsaved"> not saved</span>}
                    {!deck.valid && <span className="lb-small lb-problem"> has problems</span>}
                    {deck.ref === picks.me && <span className="lb-tag">me</span>}
                    {deck.ref === picks.opp && <span className="lb-tag">opp</span>}
                  </button>
                </td>
                <td>
                  <Pips colors={deck.colors} />
                </td>
                <td className="lb-cut">{deck.type}</td>
                {won && <td className="lb-small lb-mute">{deck.fingerprint && recordText(won[deck.fingerprint])}</td>}
              </tr>
            ))}
          </tbody>
        </table>
        {shown.length === 0 && <p className="lb-mute">No deck matches.</p>}
      </div>
      {pasting ? (
        <Paste key={side} initial={pasted} onSave={onSave} signedOut={signedOut} onUse={onUse} onClose={() => setPasting(false)} fold={fold} />
      ) : (
        <button type="button" data-testid="paste-open" onClick={() => setPasting(true)}>
          Upload or paste a list
        </button>
      )}
    </section>
  );
}

function Paste({
  initial,
  onSave,
  signedOut,
  onUse,
  onClose,
  fold,
}: {
  initial: string;
  onSave: Props["onSave"];
  signedOut: boolean;
  onUse: Props["onUse"];
  onClose: () => void;
  fold: boolean;
}) {
  const [text, setText] = useState(initial);
  const [name, setName] = useState("");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const { check, error } = useCheck(text);

  const paste = async () => {
    let read: string | null = null;
    try {
      read = await navigator.clipboard.readText();
    } catch {
      // refused, or no clipboard on this origin
    }
    if (read?.trim()) {
      setText(read);
      setStatus("Pasted.");
    } else setStatus(read === null ? "Could not read the clipboard. Paste into the field." : "The clipboard is empty.");
  };

  return (
    <div className="lb-paste lb-scroll">
      <h3>Your own list</h3>
      <div className="lb-row lb-wrap">
        <button type="button" onClick={paste}>
          Paste from clipboard
        </button>
        <label className="lb-file">
          Upload .txt
          <input
            type="file"
            accept=".txt,text/plain"
            onChange={(e) => {
              const file = e.target.files?.[0];
              if (file) void file.text().then(setText);
              e.target.value = "";
            }}
          />
        </label>
        <button type="button" onClick={onClose}>
          Close
        </button>
      </div>
      <p className="lb-mute lb-small" aria-live="polite">
        {status}
      </p>
      <textarea aria-label="Decklist" placeholder={"4 Lightning Bolt\n...\n\nSideboard\n2 Duress"} value={text} onChange={(e) => setText(e.target.value)} />
      {text.trim() && <Checks check={check} error={error} fold={fold} />}
      {onSave ? (
        <div className="lb-row lb-wrap">
          <input className="lb-grow" aria-label="Deck name" placeholder="Deck name" maxLength={100} value={name} onChange={(e) => setName(e.target.value)} />
          <button
            type="button"
            className="lb-go"
            disabled={busy || !name.trim() || !text.trim()}
            onClick={() => {
              setBusy(true);
              onSave(name.trim(), text).then(onClose, (e: Error) => {
                setStatus(e.message);
                setBusy(false);
              });
            }}
          >
            Save as my deck
          </button>
        </div>
      ) : (
        <p className="lb-mute lb-small">
          {signedOut ? "Sign in to keep your own decks." : "Your decks are not loaded, so the list can not be saved now."} A pasted list
          stays on this device.
        </p>
      )}
      <button
        type="button"
        data-testid="paste-use"
        disabled={!text.trim()}
        onClick={() => {
          onUse(text);
          onClose();
        }}
      >
        Use without saving
      </button>
    </div>
  );
}
