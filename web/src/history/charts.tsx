import { useId, useLayoutEffect, useRef, useState } from "react";
import { MIN_GAMES, percent, rate, type Statistics, type Tally } from "./model";

function Hatch({ id }: { id: string }) {
  return (
    <pattern id={id} width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
      <rect width="3" height="7" className="hi-hatch" />
    </pattern>
  );
}

/** One win rate as a bar from 0 to 100, with its numbers in words. */
export function Bar({ label, tally }: { label: string; tally: Tally }) {
  const id = useId();
  const share = rate(tally);
  return (
    <div className="hi-bar" data-games={tally.games}>
      <div className="hi-bar-text">
        <span>{label}</span>
        {share === null ? (
          <span className="hi-mute">not enough games ({tally.games})</span>
        ) : (
          <span>
            <b>{share}%</b>{" "}
            <span className="hi-mute">
              {tally.wins} of {tally.games}
            </span>
          </span>
        )}
      </div>
      <svg className="hi-track" aria-hidden="true">
        <defs>
          <Hatch id={id} />
        </defs>
        <rect width="100%" height="100%" className="hi-ground" />
        {share === null ? (
          <rect width="100%" height="100%" fill={`url(#${id})`} />
        ) : (
          <>
            <rect width={`${share}%`} height="100%" className="hi-fill" />
            <line x1="50%" x2="50%" y1="0" y2="100%" className="hi-middle" />
          </>
        )}
      </svg>
    </div>
  );
}

/** Win rate per step of time, each step with its number of games. */
export function TimeChart({ buckets, labels }: { buckets: Statistics["over_time"]; labels: string[] }) {
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 0, font: 14 });
  useLayoutEffect(() => {
    const element = box.current;
    if (!element) return;
    const observer = new ResizeObserver(() =>
      setSize({ width: element.clientWidth, font: parseFloat(getComputedStyle(element).fontSize) }),
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  // the newest steps are at the right end
  useLayoutEffect(() => {
    if (box.current) box.current.scrollLeft = box.current.scrollWidth;
  }, [size, buckets]);

  const font = Math.max(11, Math.round(size.font * 0.85));
  const width = Math.max(size.width, buckets.length * font * 4.2);
  const height = Math.round(Math.max(190, size.font * 13));
  const base = height - font * 2.9;
  const top = font * 1.6;
  const slot = width / buckets.length;
  const bar = Math.min(slot - 8, font * 5);

  return (
    <div className="hi-chart" ref={box}>
      {size.width > 0 && (
        <svg width={width} height={height} fontSize={font} role="img" aria-label="Win rate over time">
          <line x1="0" x2={width} y1={base} y2={base} className="hi-axis" />
          <line x1="0" x2={width} y1={(base + top) / 2} y2={(base + top) / 2} className="hi-half" />
          {buckets.map((bucket, i) => {
            const x = slot * i + slot / 2;
            const share = rate(bucket);
            const tall = share === null ? font * 4.2 : Math.max(2, ((base - top) * share) / 100);
            const words = bucket.games ? ["not", "enough", "games"] : ["no", "games"];
            return (
              <g key={bucket.start} textAnchor="middle" data-games={bucket.games}>
                <title>
                  {labels[i]}:{" "}
                  {share === null
                    ? `${words.join(" ")}, ${bucket.games}`
                    : `${share}%, ${bucket.wins} of ${bucket.games}`}
                </title>
                <rect
                  x={x - bar / 2}
                  y={base - tall}
                  width={bar}
                  height={tall}
                  rx="3"
                  className={share === null ? "hi-few" : "hi-fill"}
                />
                {share === null ? (
                  words.map((word, line) => (
                    <text
                      key={word}
                      x={x}
                      y={base - tall / 2 + (line - (words.length - 1) / 2) * font * 1.1 + font * 0.35}
                      className="hi-faint"
                    >
                      {word}
                    </text>
                  ))
                ) : (
                  <text x={x} y={base - tall - 4} className="hi-value">
                    {share}%
                  </text>
                )}
                <text x={x} y={base + font * 1.25} className="hi-faint">
                  {labels[i]}
                </text>
                <text x={x} y={base + font * 2.5}>
                  n={bucket.games}
                </text>
              </g>
            );
          })}
        </svg>
      )}
    </div>
  );
}

/** My deck across, the opponent's down. Blue and solid from half up, orange and
 * dashed under it, striped under the least number of games. */
export function Grid({ matchups, mine, theirs, onPick }: {
  matchups: Statistics["matchups"];
  mine: Array<[string | null, string]>;
  theirs: Array<[string | null, string]>;
  onPick: (deck: string, opponentDeck: string) => void;
}) {
  return (
    <div className="hi-grid">
      <table style={{ minWidth: `${7 + mine.length * 5}em` }}>
        <thead>
          <tr>
            <th scope="col">Against (down) / my deck</th>
            {mine.map(([key, name]) => (
              <th key={String(key)} scope="col">
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {theirs.map(([theirKey, theirName]) => (
            <tr key={String(theirKey)}>
              <th scope="row">{theirName}</th>
              {mine.map(([myKey, myName]) => {
                const found = matchups.find((m) => m.deck === myKey && m.opponent_deck === theirKey);
                const pair = `${myName} against ${theirName}`;
                if (!found)
                  return (
                    <td key={String(myKey)} data-games="0">
                      <span className="hi-mute hi-small">no games</span>
                    </td>
                  );
                const share = rate(found);
                const look = share === null ? "hi-cell-few" : found.wins * 2 >= found.games ? "hi-cell-up" : "hi-cell-down";
                const words = share === null ? `not enough games, ${found.games}` : `${share} percent of ${found.games}`;
                return (
                  <td key={String(myKey)} data-games={found.games}>
                    <button
                      type="button"
                      className={look}
                      aria-label={`${pair}, ${words}`}
                      disabled={!myKey || !theirKey}
                      onClick={() => onPick(myKey!, theirKey!)}
                    >
                      {share === null ? (
                        <>
                          <small>
                            not
                            <br />
                            enough
                            <br />
                            games
                          </small>
                          <small>n={found.games}</small>
                        </>
                      ) : (
                        <>
                          <b>{percent(found.wins / found.games)}%</b>
                          <small>
                            {found.wins} of {found.games}
                          </small>
                        </>
                      )}
                    </button>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <p className="hi-small hi-mute">
        Blue, solid edge: half or more. Orange, dashed edge: under half. Striped: fewer than {MIN_GAMES} games. Tap a
        square to filter the page to that pairing.
      </p>
    </div>
  );
}
