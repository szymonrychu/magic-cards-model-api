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
  it("skips the backlog, then follows and reconnects from the last number", async () => {
    const asked: string[] = [];
    const got: number[] = [];
    let done!: () => void;
    const finished = new Promise<void>((resolve) => (done = resolve));
    const answers: (() => Response)[] = [
      () => body('{"number":1,"type":"turn"}\n{"number":2,"type":"step"}\n'),
      () => body('\n{"number":3,"ty', 'pe":"tapped"}\n'),
      () => {
        throw new Error("the link dropped");
      },
      () => body('{"number":3,"type":"tapped"}\n{"number":4,"type":"life"}\n'),
    ];
    const stream = openStream(
      (after, follow) => `after=${after}&follow=${follow}`,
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
    expect(got).toEqual([3, 4]);
    expect(asked).toEqual(["after=0&follow=false", "after=2&follow=true", "after=3&follow=true", "after=3&follow=true", "after=4&follow=true"]);
  });
});
