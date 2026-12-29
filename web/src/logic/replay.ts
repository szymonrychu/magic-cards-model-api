import * as rawReplay from "../../../ui/replay_model.js";
import * as rawReview from "../../../ui/review_model.js";

type Json = Record<string, unknown>;
export type Transport = { index: number; playing: boolean; count: number };

export const replay = rawReplay as unknown as {
  replaySteps(review: Json): Json[];
  logMessages(review: Json, steps: Json[]): Json[];
  messagesAt(messages: Json[], steps: Json[], i: number): Json[];
  collapseMessages(messages: Json[]): Json[];
  perspective(review: Json): string;
  snapshotView(entry: Json, catalogue: Json, you: string): Json;
  omniscient(view: Json, you: string): Json;
  createTransport(options: { count: number; intervalMs?: number; now: number }): Transport;
  tick(transport: Transport, now: number): Transport;
  forward(transport: Transport, now: number): Transport;
  back(transport: Transport, now: number): Transport;
  seek(transport: Transport, i: number, now: number): Transport;
  toggle(transport: Transport, now: number): Transport;
};

export const review = rawReview as unknown as {
  frameState(snapshot: Json, catalogue: Json): Json;
  cardNamesIn(review: Json): string[];
  frameLabel(entry: Json): string;
  perspectiveOf(review: Json): string;
  reflectionOf(review: Json): Json | null;
  aiReviewsOf(review: Json): Json[];
  adviceOf(review: Json): Json[];
};
