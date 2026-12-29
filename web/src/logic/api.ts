import * as rawApi from "../../../ui/api.js";
import * as rawConfig from "../../../ui/config.js";
import * as rawAdvice from "../../../ui/advice_model.js";
import type { LogEntry } from "../api/types";

export const http = rawApi as unknown as {
  api<T = unknown>(method: string, path: string, body?: unknown): Promise<T>;
  withUid(path: string, uid: string): string;
  goToLogin(win?: Window): boolean;
  AuthRequiredError: new (status: number) => Error & { signedOut: true };
};

export const config = rawConfig as unknown as {
  loadConfig(): Promise<unknown>;
  apiBase(): string;
  lobbyBase(): string;
};

export type Advice = { seq: number; method: string; path: string; body?: unknown; summary?: string };

export const advice = rawAdvice as unknown as {
  currentAdvice(log: LogEntry[], you: string): Advice | null;
  isFresh(advice: Advice, log: LogEntry[]): boolean;
  withoutUid(path: string): string;
};
