import { useCallback, useEffect, useRef, useState } from "react";
import type { BundledDeckFacts, OwnDeck } from "../api/schema.gen";
import { bundledDecks, createDeck, deckRecords, lastDeck, ownDecks } from "./api";
import { DeckDetail } from "./DeckDetail";
import { DeckPicker } from "./DeckPicker";
import { Resume } from "../games/GameItem";
import { Nav } from "../nav/Nav";
import { GamesList, resumable, useGames } from "./Games";
import { useScreen, useScreenBox } from "./hooks";
import { MatchFields, PlacesNote, StartBar, useMatch, type Form } from "./Match";
import { AGAIN, deckList, DRAFTS_KEY, FORM_KEY, hasPick, loadAgain, loadPicks, localTexts, missingDeck, PASTED, PASTED_KEYS, PICKS_KEY, presentPick, rematchPick, type DeckEntry, type Draft, type OwnState, type Picks, type Side, type Tally } from "./model";
import { Cover, Modal, Pips, Tag } from "./parts";
import "./lobby.css";

function stored(key: string) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function keep(key: string, value: string) {
  try {
    if (value) localStorage.setItem(key, value);
    else localStorage.removeItem(key);
  } catch {
    // no storage: the defaults next time
  }
}

function loadForm(): Form {
  const form = { name: "", opponent: "", seed: "", buddy: false, bo3: false };
  try {
    const saved = JSON.parse(stored(FORM_KEY) ?? "{}");
    return { ...form, name: saved.name ?? "", opponent: saved.opponent ?? "", buddy: !!saved.buddy, bo3: !!saved.bo3, pair: saved.pair };
  } catch {
    return form;
  }
}

function loadDrafts(): Record<string, Draft> {
  try {
    return JSON.parse(stored(DRAFTS_KEY) ?? "{}") ?? {};
  } catch {
    return {};
  }
}

export function Lobby({ buildId }: { buildId: string }) {
  const [bundled, setBundled] = useState<BundledDeckFacts[] | null>(null);
  /** Undefined until answered, null without a login. */
  const [own, setOwn] = useState<OwnDeck[] | null | undefined>(undefined);
  const [failed, setFailed] = useState({ bundled: false, own: false });
  const [won, setWon] = useState<Record<string, Tally> | null>(null);
  const [error, setError] = useState("");
  const [pasted, setPasted] = useState(() => ({ me: stored(PASTED_KEYS.me) ?? "", opp: stored(PASTED_KEYS.opp) ?? "" }));
  const [again] = useState(() => loadAgain(localStorage));
  const [picks, setPicks] = useState<Picks>(() => loadPicks(localStorage));
  const [last, setLast] = useState<string | null>(null);
  const [side, setSide] = useState<Side>("me");
  const [shown, setShown] = useState<string>();
  const [drafts, setDrafts] = useState(loadDrafts);
  const [form, setForm] = useState(loadForm);
  const [version, setVersion] = useState(0);
  const [screen, go] = useScreen();
  const { width, height } = useScreenBox();
  const games = useGames();

  const wide = width >= 700 && height >= 500;
  const columns = width >= 1000 ? 3 : 2;
  const phone = Math.min(width, height) < 500;
  const short = height < 500;

  const loadOwn = useCallback(() => ownDecks().then(setOwn), []);
  const load = useCallback(() => {
    bundledDecks().then(setBundled, (e: Error) => {
      setError(e.message);
      setFailed((now) => ({ ...now, bundled: true }));
    });
    loadOwn().catch((e: Error) => {
      setError(e.message);
      setFailed((now) => ({ ...now, own: true }));
    });
    deckRecords().then(setWon, (e: Error) => setError(e.message));
  }, [loadOwn]);
  useEffect(load, [load]);
  // only picks the deck and its caption: nothing waits for it
  useEffect(() => void lastDeck().then(setLast, () => {}), []);
  /** Until then the newest result may still choose the deck. */
  const untouched = useRef(true);
  useEffect(() => {
    const touch = () => void (untouched.current = false);
    window.addEventListener("pointerdown", touch, true);
    window.addEventListener("keydown", touch, true);
    return () => {
      window.removeEventListener("pointerdown", touch, true);
      window.removeEventListener("keydown", touch, true);
    };
  }, []);

  const decks = deckList(bundled ?? [], own ?? [], pasted, again);
  const local = localTexts(pasted, again);
  const played = last ? rematchPick(decks, last, "me") : AGAIN.me;
  useEffect(() => {
    if (screen !== "home") untouched.current = false;
    if (!untouched.current || played === AGAIN.me || hasPick(localStorage)) return;
    untouched.current = false;
    setPicks((now) => ({ ...now, me: played }));
  }, [screen, played]);
  const me = presentPick(decks, picks.me, "me", bundled !== null);
  const opp = presentPick(decks, picks.opp, "opp", bundled !== null);
  const ownState: OwnState = own ? "loaded" : own === null ? "anonymous" : failed.own ? "failed" : "loading";
  const why = (deck: DeckEntry | undefined, to: Side) =>
    deck ? "" : `${to === "me" ? "Your deck" : "Opponent's deck"}: ${missingDeck(picks[to], ownState, failed.bundled)}`;
  const waiting = why(me, "me") || why(opp, "opp");
  const retry =
    failed.bundled || failed.own
      ? () => {
          setError("");
          setFailed({ bundled: false, own: false });
          load();
        }
      : undefined;
  const picked = { me, opp };
  const current = decks.find((d) => d.ref === shown) ?? picked[side];
  const match = useMatch(me, opp, waiting, retry, local, form, version, wide ? columns === 3 || screen === "match" : screen === "match");

  const pick = (to: Side, ref: string) => {
    setPicks({ ...picks, [to]: ref });
    // only what the player picked: a deck only shown is not a pick
    keep(PICKS_KEY, JSON.stringify({ ...JSON.parse(stored(PICKS_KEY) ?? "{}"), [to]: ref }));
  };
  const changeForm = (next: Form) => {
    setForm(next);
    keep(FORM_KEY, JSON.stringify({ name: next.name, opponent: next.opponent, buddy: next.buddy, bo3: next.bo3, pair: next.pair }));
  };
  const changePasted = (to: Side, text: string) => {
    setPasted((now) => ({ ...now, [to]: text }));
    keep(PASTED_KEYS[to], text);
  };
  const changeDraft = (ref: string, draft: Draft | null) =>
    setDrafts((now) => {
      const next = { ...now };
      if (draft) next[ref] = draft;
      else delete next[ref];
      keep(DRAFTS_KEY, Object.keys(next).length ? JSON.stringify(next) : "");
      return next;
    });
  const choose = (to: Side) => {
    setSide(to);
    setShown(picked[to]?.ref);
    go("decks");
  };
  const show = (deck: string) => {
    setShown(deck);
    go("deck");
  };
  const changed = async (ref?: string) => {
    await loadOwn();
    setVersion((v) => v + 1);
    setShown(ref);
    if (!ref) go("decks");
  };

  const picker = (
    <DeckPicker
      decks={decks}
      side={side}
      onSide={(to) => {
        setSide(to);
        setShown(undefined);
      }}
      picks={{ me: me?.ref ?? "", opp: opp?.ref ?? "" }}
      current={current?.ref}
      unsaved={Object.keys(drafts)}
      onPick={(ref) => {
        pick(side, ref);
        show(ref);
      }}
      onSave={
        own
          ? (async (name, text) => {
          const made = await createDeck(name, text);
          await loadOwn();
          pick(side, `own:${made.id}`);
          show(`own:${made.id}`);
        })
          : null
      }
      signedOut={own === null}
      onUse={(text) => {
        changePasted(side, text);
        pick(side, PASTED[side]);
        show(PASTED[side]);
      }}
      pasted={pasted[side]}
      fold={phone}
      won={won}
    />
  );

  const detail = current ? (
    <DeckDetail
      key={current.ref}
      deck={current}
      won={won}
      local={local}
      picks={{ me: me?.ref ?? "", opp: opp?.ref ?? "" }}
      signedIn={!!own}
      draft={drafts[current.ref]}
      onDraft={changeDraft}
      onUse={(to) => pick(to, current.ref)}
      onChanged={changed}
      onForgetPasted={(of) => {
        changePasted(of, "");
        setShown(undefined);
        go("decks");
      }}
      onPasted={changePasted}
      fold={phone}
    />
  ) : (
    <p className="lb-mute">{waiting || "Loading the decks..."}</p>
  );

  const fields = <MatchFields match={match} decks={picked} unsaved={Object.keys(drafts)} form={form} onForm={changeForm} onChoose={choose} fold={phone} />;
  const live = resumable(games.rows);
  const resume = live && <Resume row={live} />;
  const note = error && (
    <div className="lb-note lb-err">
      <p>{error}</p>
      {retry && (
        <button type="button" onClick={retry}>
          Try again
        </button>
      )}
    </div>
  );
  const footer = <p className="lb-mute lb-small lb-build">build {buildId} - <a className="about-link" href="#about">About</a></p>;

  const tiles = (list: DeckEntry[]) => (
    <div className="lb-strip">
      {list.map((deck) => (
        <button
          key={deck.ref}
          type="button"
          className="lb-tile"
          aria-current={deck.ref === me?.ref}
          onClick={() => {
            setSide("me");
            pick("me", deck.ref);
            show(deck.ref);
          }}
        >
          <Cover deck={deck} />
          <span className="lb-tile-name">{deck.name}</span>
          <span className="lb-row lb-small lb-mute">
            <Pips colors={deck.colors} />
            {deck.own ? "yours" : "bundled"}
          </span>
        </button>
      ))}
    </div>
  );

  const home = () => {
    const mine = decks.filter((d) => d.own);
    const hero = (
      <section className="lb-hero lb-panel" data-testid="hero">
        {me && <Cover deck={me} />}
        <div className="lb-grow">
          <p className="lb-mute lb-small">{last && me?.fingerprint === last ? "Last played deck" : "Your deck"}</p>
          <h2>{me?.name ?? "..."}</h2>
          {!me && <p className="lb-small">{missingDeck(picks.me, ownState, failed.bundled)}</p>}
          {me && (
            <div className="lb-row lb-wrap lb-small">
              <Pips colors={me.colors} />
              {me.type && <Tag>{me.type}</Tag>}
              <Tag>{me.own ? "yours" : "bundled"}</Tag>
            </div>
          )}
          <button type="button" className="lb-go lb-play" data-testid="play" onClick={() => go("match")}>
            Play
          </button>
          <div className="lb-row lb-wrap">
            <button type="button" onClick={() => choose("me")}>
              Change deck
            </button>
            {me && !short && (
              <button type="button" onClick={() => show(me.ref)}>
                View list
              </button>
            )}
          </div>
        </div>
      </section>
    );
    const strip = (
      <section>
        <div className="lb-row">
          <h3 className="lb-grow">{mine.length ? "My decks" : "Decks"}</h3>
          <button type="button" onClick={() => choose("me")}>
            All {decks.length}
          </button>
        </div>
        {tiles(mine.length ? mine : decks)}
      </section>
    );
    return (
      <div className="lb-body lb-scroll">
        <div className={short ? "lb-home lb-home-short" : "lb-home"}>
          <div className="lb-col">
            {note}
            {resume}
            <PlacesNote match={match} />
            {hero}
          </div>
          <div className="lb-col">
            {strip}
            <GamesList games={games} />
            {footer}
          </div>
        </div>
      </div>
    );
  };

  const phoneScreen = () => {
    if (screen === "decks") return <div className="lb-body lb-single">{note}{picker}</div>;
    if (screen === "deck")
      return (
        <div className="lb-body lb-scroll">
          {note}
          {detail}
        </div>
      );
    return (
      <>
        {home()}
        {screen === "match" && (
          <Modal label="Match setup" onClose={() => go("home")}>
            <div className="lb-sheet">
              <div className="lb-row lb-sheet-head">
                <b className="lb-grow">Match setup</b>
                <button type="button" onClick={() => go("home")}>
                  Close
                </button>
              </div>
              <div className="lb-sheet-body lb-scroll">{fields}</div>
              <StartBar match={match} />
            </div>
          </Modal>
        )}
      </>
    );
  };

  const matchPane = (
    <>
      <div className="lb-panel lb-scroll lb-match-pane">
        <h3>Match</h3>
        {fields}
      </div>
      <StartBar match={match} />
    </>
  );

  const table = () => (
    <div className={`lb-table-cols lb-cols-${columns}`}>
      <section className="lb-column">
        {note}
        {picker}
      </section>
      {columns === 3 ? (
        <>
          <section className="lb-column lb-panel lb-scroll">{detail}</section>
          <section className="lb-column">
            {resume}
            {matchPane}
            <div className="lb-scroll lb-games-pane">
              <GamesList games={games} />
              {footer}
            </div>
          </section>
        </>
      ) : (
        <section className="lb-column">
          {resume}
          {screen === "match" ? (
            <>
              <button type="button" onClick={() => go("home")}>
                Show the decklist
              </button>
              {matchPane}
            </>
          ) : (
            <>
              <button type="button" className="lb-go" data-testid="play" onClick={() => go("match")}>
                Set up a match
              </button>
              <div className="lb-panel lb-scroll lb-detail-pane">{detail}</div>
            </>
          )}
          <div className="lb-scroll lb-games-pane">
            <GamesList games={games} />
            {footer}
          </div>
        </section>
      )}
    </div>
  );

  const nav = <Nav current={screen} wide={wide} go={go} />;

  return (
    <main className={`lobby-app${phone ? " lb-phone" : ""}`} data-testid="lobby" data-screen={screen}>
      {!wide && !(phone && height > width) && <header className="lb-top">{nav}</header>}
      {wide && (
        <header className="lb-top">
          <b>magic-cards-model</b>
          {nav}
        </header>
      )}
      {wide ? table() : phoneScreen()}
      {!wide && phone && height > width && nav}
    </main>
  );
}
