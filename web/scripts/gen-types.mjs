// Writes src/api/schema.gen.ts from ../openapi.json: `npm run types`.
/* global URL */
import { readFileSync, writeFileSync } from "node:fs";

const ROOTS = [
  "GameStateView",
  "GameLogResponse",
  "LegalActionsResponse",
  "AffordancesResponse",
  "ActionOutcome",
  "DecideResponse",
  "DecideForcedResponse",
  "LobbyGamesResponse",
  "NewUiGameResponse",
  "BundledDeckFactsResponse",
  "OwnDecksResponse",
  "DeckValidation",
  "Places",
  "SeatPairsResponse",
  "PastGamesResponse",
  "PastGameSetup",
  "StatisticsResponse",
  "MatchView",
  "MatchesResponse",
  "MatchReview",
  "PassingView",
  "PassingUpdate",
  "RunRequest",
];
const schemas = JSON.parse(readFileSync(new URL("../../openapi.json", import.meta.url))).components.schemas;
const wanted = new Set();

function type(s) {
  if (s.$ref) {
    const name = s.$ref.split("/").pop();
    add(name);
    return name;
  }
  if (s.const !== undefined) return JSON.stringify(s.const);
  if (s.enum) return s.enum.map((v) => JSON.stringify(v)).join(" | ");
  const union = s.anyOf || s.oneOf;
  if (union) return [...new Set(union.map(type))].join(" | ");
  if (s.type === "array") return `Array<${s.items ? type(s.items) : "unknown"}>`;
  if (s.type === "string") return "string";
  if (s.type === "integer" || s.type === "number") return "number";
  if (s.type === "boolean") return "boolean";
  if (s.type === "null") return "null";
  if (s.properties) return object(s);
  if (s.type === "object") {
    const value = s.additionalProperties;
    return `Record<string, ${value && value !== true ? type(value) : "unknown"}>`;
  }
  return "unknown";
}

function object(s) {
  const required = new Set(s.required || []);
  const fields = Object.entries(s.properties || {}).map(
    ([key, value]) => `  ${JSON.stringify(key)}${required.has(key) ? "" : "?"}: ${type(value)};`,
  );
  return `{\n${fields.join("\n")}\n}`;
}

const done = new Map();
function add(name) {
  if (wanted.has(name)) return;
  wanted.add(name);
  done.set(name, `export type ${name} = ${type(schemas[name])};`);
}
ROOTS.forEach(add);

const body = [...done.keys()].sort().map((name) => done.get(name)).join("\n\n");
writeFileSync(
  new URL("../src/api/schema.gen.ts", import.meta.url),
  `// Generated from openapi.json by scripts/gen-types.mjs. Do not edit.\n\n${body}\n`,
);
