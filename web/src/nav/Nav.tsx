import "./nav.css";

const LINKS = [
  ["home", "/", "Home"],
  ["decks", "/#decks", "Decks"],
  ["deck", "/#deck", "Deck"],
  ["match", "/#match", "Match"],
  ["history", "/history", "History"],
] as const;

export type NavPlace = (typeof LINKS)[number][0];

/** The pages of the site: Home and History on a wide box, where decks, deck and
 * match are all on Home. `go` switches the lobby's screens without loading. */
export function Nav({ current, wide, go }: { current: NavPlace; wide: boolean; go?: (to: Exclude<NavPlace, "history">) => void }) {
  return (
    <nav className="app-nav" aria-label="Pages">
      {LINKS.filter(([key]) => !wide || key === "home" || key === "history").map(([key, href, label]) => (
        <a
          key={key}
          href={href}
          aria-current={current === key ? "page" : undefined}
          onClick={(event) => {
            if (!go || key === "history" || event.metaKey || event.ctrlKey) return;
            event.preventDefault();
            go(key);
          }}
        >
          {label}
        </a>
      ))}
    </nav>
  );
}
