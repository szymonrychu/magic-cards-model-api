import { describe, expect, it } from "vitest";
import { openStream, type GameEvent } from "./stream";

const body = (...chunks: string[]) =>
  new Response(
    new ReadableStream({
      start(c) {
        for (const chunk of chunks) c.enqueue(new TextEncoder().encode(chunk));
        c.close();
      },
    }),
  );

describe("the event stream", () => {
  it("starts after the board's number, reconnects from the last one and never plays one twice", async () => {
    const asked: string[] = [];
    const got: number[] = [];
    let done!: () => void;
    const finished = new Promise<void>((resolve) => (done = resolve));
    const answers: (() => Response)[] = [
      () => body('\n{"number":8,"ty', 'pe":"tapped"}\n{"number":8,"type":"tapped"}\n'),
      () => {
        throw new Error("the link dropped");
      },
      () => body('{"number":8,"type":"tapped"}\n{"number":9,"type":"life"}\n{"number":7,"type":"turn"}\n'),
    ];
    const stream = openStream(
      (after) => `after=${after}`,
      7,
      (events: GameEvent[]) => got.push(...events.map((e) => e.number)),
      {
        fetcher: (async (url: string) => {
          asked.push(url);
          const next = answers.shift();
          if (next) return next();
          done();
          stream.stop();
          return body();
        }) as typeof fetch,
        wait: async () => {},
      },
    );
    stream.start();
    await finished;
    expect(got).toEqual([8, 9]);
    expect(asked).toEqual(["after=7", "after=8", "after=8", "after=9"]);
  });
});
