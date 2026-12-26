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

  const PANELS = [
    "turn-info", "opp-badge", "my-badge", "prompt-box", "casting-strip", "priority-box", "ai-stall-banner",
    "ai-loading-banner", "toast", "popover", "decision-popover", "decision-window", "modal", "start-error",
  ];
  const ROWS = [
    "opp-lands-cards", "opp-battlefield", "stack-row", "my-battlefield", "my-lands-cards", "my-hand",
    "permitted-row",
  ];

  function card(e) {
    const name = e.getAttribute("aria-label") || e.title || e.querySelector("img")?.alt || text(e) || "?";
    const tapped = /tapped/.test(e.className) ? " (T)" : "";
    const marked = /castable|playable|legal|selectable|target/.test(e.className) ? " *" : "";
    return name.slice(0, 60) + tapped + marked;
  }

  function state() {
    const steps = [...document.querySelectorAll("#phase-track li")].filter((e) => /active|current/.test(e.className));
    const seen = { step: steps.map(text).join() };
    for (const id of PANELS) {
      const e = document.getElementById(id);
      if (e && visible(e) && text(e)) seen[id] = text(e).slice(0, 500);
    }
    for (const id of ROWS) {
      const cards = all(`#${id} [data-card-id]`).map(card);
      if (cards.length) seen[id] = cards;
    }
    const offered = all("#decision-window [aria-label], #decision-popover [aria-label]");
    if (offered.length) seen["decision-cards"] = offered.map((e) => e.getAttribute("aria-label"));
    seen.buttons = all("button, [role=button]")
      .filter((b) => !b.disabled)
      .map(text)
      .filter((b) => b && !/^(Concede|Report|Lobby|graveyard|exile|command)/.test(b));
    return seen;
  }

  function find(what, index) {
    const wanted = what.toLowerCase();
    const controls = all("button, [role=button], label, [data-card-id], input, select");
    const name = (e) =>
      ((e.tagName === "BUTTON" && e.innerText.trim()) || e.getAttribute("aria-label") || e.title ||
        e.querySelector?.("img")?.alt || e.innerText || "")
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

  window.__play = { state, find, point };
})();
