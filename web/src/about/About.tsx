import phaseIcons from "../board/phaseIcons.NOTICE.txt?raw";
import "./about.css";

/** What the page's bundle ships: the production dependencies and what they bring. */
const LIBRARIES = ["React (react)", "React DOM (react-dom)", "Scheduler (scheduler)"];

export function About() {
  return (
    <main className="about" data-testid="about">
      <div>
        <a className="about-link" href="/">
          Home
        </a>
        <h1>About</h1>
        <h2>Fan Content notice</h2>
        <p>
          magic-cards-model is unofficial Fan Content permitted under the Fan Content Policy. Not approved/endorsed by Wizards. Portions of the materials used are property of
          Wizards of the Coast. (c)Wizards of the Coast LLC.
        </p>
        <h2>Cards</h2>
        <p>
          Thanks to <a href="https://scryfall.com">Scryfall</a> for the card data and pictures.
        </p>
        <h2>Used parts</h2>
        <ul>
          {LIBRARIES.map((name) => (
            <li key={name}>{name}: MIT licence, Copyright (c) Meta Platforms, Inc. and affiliates.</li>
          ))}
          <li>Phase icons: phase-rs and Tabler Icons, MIT licence.</li>
        </ul>
        <p>The MIT licence text below applies to each of them.</p>
        {phaseIcons.split("\n\n").map((paragraph) => (
          <p className={paragraph.startsWith("Copyright") ? "about-licence about-lines" : "about-licence"} key={paragraph}>
            {paragraph}
          </p>
        ))}
      </div>
    </main>
  );
}
