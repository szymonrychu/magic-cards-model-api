// The two readers `page.py` runs in the page: what is on screen, and where a control is.
(() => {
  const visible = (e) => {
    const r = e.getBoundingClientRect();
    return (
      r.width > 1 && r.height > 1 && getComputedStyle(e).visibility !== "hidden" && !e.closest("[hidden]") &&
      r.x < innerWidth && r.y < innerHeight && r.right > 0 && r.bottom > 0
    );
  };
  const all = (selector) => [...document.querySelectorAll(selector)].filter(visible);
  const text = (e) => e.innerText.replace(/\s+/g, " ").trim();

  const byId = (id) => all(`[data-testid="${id}"]`)[0];
  const label = (e) => e.getAttribute("aria-label") || text(e);

  const PANELS = [
    "turn", "phase", "opp-life", "my-life", "connection", "casting-strip", "decision-window", "menu-popup",
    "sheet", "game-over", "places-full",
  ];
  const ROWS = ["opp-lands", "opp-creatures", "stack-row", "my-creatures", "my-lands", "my-hand"];

  /** A card's spoken name up to its zone; a printed name may hold commas. */
  const cardName = (said) => said.split(/, (?:face down|hand|battlefield|graveyard|exile|command|stack|library|sideboard)(?=,|$)/)[0];

  /** The cards of a row, to be clicked by id: a name may stand in two rows. */
  function cards(row) {
    return all(`[data-testid="${row}"] [data-card-id]`).map((e) => ({ id: e.dataset.cardId, line: card(e) }));
  }

  function card(e) {
    const said = e.getAttribute("aria-label") || text(e) || "?";
    const tapped = /, tapped(,|$)/.test(said) ? " (T)" : "";
    const marked = /, can be played now(,|$)/.test(said) || /is-(candidate|chosen)/.test(e.className) ? " *" : "";
    return cardName(said).slice(0, 60) + tapped + marked;
  }

  /** Who the game waits for: over, decision (a window or a cast is open), me or opponent. */
  function waitingFor() {
    if (byId("game-over") || byId("show-result")) return "over";
    if (byId("decision-window") || byId("casting-strip")) return "decision";
    const main = byId("main-button");
    return main && !main.disabled && text(main) !== "Stop" ? "me" : "opponent";
  }

  function state() {
    const seen = { waiting: waitingFor() };
    for (const id of PANELS) {
      const e = byId(id);
      if (e && label(e)) seen[id] = (id.endsWith("life") ? label(e) : text(e)).slice(0, 500);
    }
    for (const id of ROWS) {
      const cards = all(`[data-testid="${id}"] [data-card-id]`).map(card);
      if (cards.length) seen[id] = cards;
    }
    const offered = all('[data-testid="decision-window"] [data-pick]');
    if (offered.length) seen["decision-cards"] = offered.map(label);
    seen.buttons = all("button, [role=button], [role=menuitem]")
      .filter((b) => !b.disabled && !b.matches("[data-card-id], [data-pick], .pile, .life") && !b.closest('[data-testid="phase-strip"]'))
      .map(text)
      .filter(Boolean);
    return seen;
  }

  function find(what, index) {
    const wanted = what.toLowerCase();
    const controls = all("button, [role=button], [role=menuitem], label, [data-card-id], input, select");
    const name = (e) =>
      (e.dataset.cardId
        ? cardName(e.getAttribute("aria-label") || "")
        : (e.tagName === "BUTTON" && e.innerText.trim()) || e.getAttribute("aria-label") || e.title || e.innerText || "")
        .replace(/\s+/g, " ").trim().toLowerCase();
    let found = controls.filter((e) => e.dataset.cardId === what || e.dataset.testid === what || name(e) === wanted);
    if (!found.length) found = controls.filter((e) => name(e).includes(wanted));
    const e = found[index];
    if (!e) return null;
    e.scrollIntoView({ block: "nearest", inline: "nearest" });
    const r = e.getBoundingClientRect();
    const x = r.x + Math.min(r.width / 2, r.width - 3);
    const y = r.y + r.height / 2;
    const top = document.elementFromPoint(x, y);
    const covered = !(e === top || e.contains(top)) && (top?.id || top?.className || top?.tagName);
    return { x, y, of: found.length, w: Math.round(r.width), h: Math.round(r.height), covered };
  }

  function point(selector) {
    const e = all(selector)[0];
    if (!e) return null;
    const r = e.getBoundingClientRect();
    return { x: r.x + r.width / 2, y: r.y + r.height / 2 };
  }

  window.__play = { state, cards, find, point };
})();
