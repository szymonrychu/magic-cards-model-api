/* The board in a real browser: every always-visible item present, inside the box
 * and uncovered, tapped at 90 degrees, no text cut, over sizes and saved boards.
 *
 *   node src/board/check.mjs [url] [shot-dir] [WxH,...] [board,...]
 *
 * With no url (or "-") it starts its own dev server; card pictures then need
 * the API, without it cards are drawn. Needs a Chromium already on the machine
 * (CHROME_BIN, Playwright's cache, or an installed Chrome). */
/* global process, console, fetch, WebSocket, setTimeout, Buffer, AbortSignal */
/* global document, innerWidth, innerHeight, getComputedStyle, DOMMatrix */
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { join } from "node:path";
import { createServer } from "vite";

const SIZES = "390x844 844x390 768x1024 1024x768 884x1104 841x701 600x600 1280x720 1920x1080 2560x1440 5120x2880 382x580 594x368 669x867 951x585";
const BOARDS = "early normal crowded states combat";
// Fonts differ by machine: small boxes are checked again in a wide one.
const WIDE = `* { font-family: Verdana, "DejaVu Sans", monospace !important; letter-spacing: 0.08em !important; }`;
const [url = "-", shots, sizes, boards] = process.argv.slice(2);

let server = null;
let base = url;
if (url === "-") {
  server = await createServer({ logLevel: "silent", server: { host: "127.0.0.1", port: 0 } });
  await server.listen();
  base = `http://127.0.0.1:${server.httpServer.address().port}`;
}

function chromium() {
  if (process.env.CHROME_BIN) return process.env.CHROME_BIN;
  for (const root of [join(homedir(), "Library/Caches/ms-playwright"), join(homedir(), ".cache/ms-playwright")]) {
    if (!existsSync(root)) continue;
    for (const dir of readdirSync(root).filter((d) => d.startsWith("chromium_headless_shell-")).sort().reverse()) {
      for (const platform of readdirSync(join(root, dir))) {
        for (const name of ["chrome-headless-shell", "headless_shell"]) {
          const path = join(root, dir, platform, name);
          if (existsSync(path)) return path;
        }
      }
    }
  }
  const installed = [
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  ].find((path) => existsSync(path));
  if (installed) return installed;
  throw new Error("no Chromium found, set CHROME_BIN");
}

const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
let profile = null;
let browser = null;
// how Chrome ended, once it has
let ended = null;
let closed = null;
let stderr = "";

function launch() {
  const path = chromium();
  profile = mkdtempSync(join(tmpdir(), "board-check-"));
  // port 0: Chrome takes a free one and writes it to DevToolsActivePort in the profile
  browser = spawn(path, ["--remote-debugging-port=0", `--user-data-dir=${profile}`, "--headless", "--hide-scrollbars", ...(process.env.CI ? ["--no-sandbox"] : []), "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
  browser.stderr.setEncoding("utf8").on("data", (text) => (stderr = (stderr + text).slice(-4000)));
  browser.on("exit", (code, signal) => (ended = signal ? `killed by ${signal}` : `exit code ${code}`));
  browser.on("error", (error) => (ended = error.message));
  closed = new Promise((done) => browser.on("close", done));
}

async function connect() {
  const until = Date.now() + 60_000;
  while (!ended && Date.now() < until) {
    try {
      const port = Number(readFileSync(join(profile, "DevToolsActivePort"), "utf8").split("\n")[0]);
      const list = await fetch(`http://127.0.0.1:${port}/json`, { signal: AbortSignal.timeout(5000) });
      const target = (await list.json()).find((t) => t.type === "page");
      if (target) {
        const socket = new WebSocket(target.webSocketDebuggerUrl);
        await new Promise((done, fail) => {
          socket.onopen = done;
          socket.onerror = fail;
          setTimeout(fail, 5000).unref();
        });
        return socket;
      }
    } catch {
      /* not up yet */
    }
    await sleep(100);
  }
  // the last of its output may still be on the way
  if (ended) await Promise.race([closed, sleep(500)]);
  const tail = stderr.trim().split("\n").slice(-20).join("\n");
  throw new Error(`Chromium ${ended ? `stopped: ${ended}` : "did not answer in 60 s"}\n${tail || "(nothing on stderr)"}`);
}

async function stop() {
  if (browser && !ended) {
    browser.kill();
    for (let i = 0; i < 50 && !ended; i++) await sleep(100);
    if (!ended) browser.kill("SIGKILL");
  }
  browser?.stderr.destroy();
  await server?.close();
  await sleep(500);
  if (profile) rmSync(profile, { recursive: true, force: true, maxRetries: 5 });
}

const MUST = [
  ...["my", "opp"].flatMap((s) => ["life", "library", "graveyard", "exile", "hand-count", "lands", "creatures", "hand"].map((n) => `${s}-${n}`)),
  "phase", "phase-strip", "turn", "main-button",
];

/** Runs in the page. */
function inspect(must) {
  const out = { fails: [], tapped: 0, small: null, cards: 0 };
  const fail = (text) => out.fails.push(text);
  const W = innerWidth;
  const H = innerHeight;
  const name = (e) => (e.closest("[data-card-id]")?.getAttribute("aria-label") ?? e.className).slice(0, 50);
  for (const id of must) {
    const found = document.querySelectorAll(`[data-testid="${id}"]`);
    if (found.length !== 1) {
      fail(`${id}: ${found.length} of it`);
      continue;
    }
    const e = found[0];
    const r = e.getBoundingClientRect();
    if (r.width < 8 || r.height < 8) fail(`${id}: ${r.width}x${r.height}`);
    if (r.left < 0 || r.top < 0 || r.right > W + 0.5 || r.bottom > H + 0.5) fail(`${id}: outside the box`);
    for (const fx of [0.12, 0.5, 0.88]) {
      for (const fy of [0.18, 0.5, 0.82]) {
        const hit = document.elementFromPoint(r.left + r.width * fx, r.top + r.height * fy);
        if (hit && !e.contains(hit)) fail(`${id}: covered by ${name(hit)}`);
      }
    }
  }
  for (const zone of document.querySelectorAll('[data-testid$="-lands"], [data-testid$="-creatures"]')) {
    const q = zone.getBoundingClientRect();
    for (const card of zone.querySelectorAll(".card")) {
      const r = card.getBoundingClientRect();
      if (r.left < q.left - 1 || r.right > q.right + 1 || r.top < q.top - 1 || r.bottom > q.bottom + 1) {
        fail(`${name(card)}: leaves ${zone.dataset.testid}`);
      }
    }
  }
  for (const step of document.querySelectorAll(".step")) {
    const r = step.getBoundingClientRect();
    if (r.width < 24 || r.height < 16) fail(`${step.dataset.testid}: ${Math.round(r.width)}x${Math.round(r.height)}`);
  }
  let smallest = Infinity;
  for (const card of document.querySelectorAll("[data-testid$=-lands] .card, [data-testid$=-creatures] .card, [data-testid=my-hand] .card")) {
    out.cards++;
    const transform = getComputedStyle(card).transform;
    if (card.classList.contains("is-tapped")) {
      out.tapped++;
      const m = new DOMMatrix(transform);
      const degrees = (Math.atan2(m.b, m.a) * 180) / Math.PI;
      if (Math.abs(degrees - 90) > 0.001) fail(`${name(card)}: turned ${degrees}`);
    } else if (transform !== "none") fail(`${name(card)}: turned though untapped`);
    smallest = Math.min(smallest, card.offsetWidth);
    // the artist line of a whole card stays clear
    if (card.classList.contains("card-whole") && !card.classList.contains("is-tapped")) {
      const r = card.getBoundingClientRect();
      const line = r.bottom - r.height * 0.07;
      for (const mark of card.querySelectorAll(".chip, .card-stats b")) {
        if (mark.getBoundingClientRect().bottom > line) fail(`${name(card)}: ${mark.className} on the artist line`);
      }
    }
  }
  out.small = smallest === Infinity ? null : smallest;
  // text: whole, or at least three letters of a name that ends in dots
  const texts = ".card-name, .chip, .card-stats b, .card-count, .label, .button, .pile span, .mark, .mana, .panel-name, .life";
  for (const e of document.querySelectorAll(texts)) {
    if (!e.textContent.trim()) continue;
    const r = e.getBoundingClientRect();
    const size = parseFloat(getComputedStyle(e).fontSize);
    if (getComputedStyle(e).textOverflow === "ellipsis") {
      if (e.clientWidth < Math.min(size * 1.5, e.scrollWidth)) fail(`text cut to nothing: "${e.textContent}" in ${name(e)}`);
    } else if (e.scrollWidth > e.clientWidth + 1 && e.clientWidth > 0) {
      fail(`text clipped: "${e.textContent}" ${e.scrollWidth}/${e.clientWidth} ${e.className}`);
    }
    const holder = e.closest(".panel, [data-testid=phase], [data-testid=turn], button.button");
    if (holder && !e.closest(".card")) {
      const q = holder.getBoundingClientRect();
      if (r.left < q.left - 1 || r.right > q.right + 1 || r.top < q.top - 1 || r.bottom > q.bottom + 1) {
        fail(`text outside its box: "${e.textContent.trim()}" ${e.className}`);
      }
    }
  }
  // every art tile keeps the start of its name in sight: marks take clicks here so that they count as cover
  const seen = document.head.appendChild(document.createElement("style"));
  seen.textContent = ".card *, .card-count { pointer-events: auto !important; }";
  for (const plate of document.querySelectorAll("[data-testid] .card-tile .card-name")) {
    // offset sizes are the plate's own, before any turn: the text runs along the width
    const turned = !!plate.closest(".is-tapped");
    const r = plate.getBoundingClientRect();
    const hidden = [0.05, 0.12, 0.19, 0.26, 0.33].filter((at) => {
      const x = turned ? r.left + r.width / 2 : r.left + r.width * at;
      const y = turned ? r.top + r.height * at : r.top + r.height / 2;
      const hit = document.elementFromPoint(x, y);
      return !hit || !plate.contains(hit);
    });
    if (hidden.length) fail(`${name(plate)}: name plate covered at ${hidden.length} of 5 points`);
  }
  // a whole card prints its name itself: its start stays in sight, turned or not
  for (const card of document.querySelectorAll("[data-testid] .card-whole:not(.is-tucked)")) {
    if (card.querySelector(".card-name, .card-face-down")) continue;
    const turned = card.classList.contains("is-tapped");
    const r = card.getBoundingClientRect();
    const hidden = [0.09, 0.15, 0.21, 0.27].filter((at) => {
      const x = turned ? r.left + r.width * 0.935 : r.left + r.width * at;
      const y = turned ? r.top + r.height * at : r.top + r.height * 0.065;
      const hit = document.elementFromPoint(x, y);
      return !hit || hit.closest(".card") !== card;
    });
    if (hidden.length) fail(`${name(card)}: printed name covered at ${hidden.length} of 4 points`);
  }
  // the chips of a turned card are on the side that stays in sight
  for (const chip of document.querySelectorAll("[data-testid] .card.is-tapped:not(.is-tucked) .chip")) {
    const card = chip.closest(".card");
    const r = chip.getBoundingClientRect();
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (!hit || hit.closest(".card") !== card) fail(`${name(card)}: chip "${chip.textContent}" covered`);
  }
  // the power/toughness, loyalty or damage of every card: our plate, else the printed one
  for (const card of document.querySelectorAll("[data-testid] .card:not(.is-tucked)")) {
    if (!/, -?\d+\/-?\d+|loyalty|damage/.test(card.getAttribute("aria-label"))) continue;
    const turned = card.classList.contains("is-tapped");
    const r = card.getBoundingClientRect();
    const own = [...card.querySelectorAll(".card-stats b")];
    const points = own.length
      ? own.map((b) => b.getBoundingClientRect()).map((q) => [q.left + q.width / 2, q.top + q.height / 2])
      : [turned ? [r.left + r.width * 0.085, r.top + r.height * 0.86] : [r.left + r.width * 0.86, r.top + r.height * 0.915]];
    for (const [x, y] of points) {
      const hit = document.elementFromPoint(x, y);
      if (y < H && (!hit || hit.closest(".card") !== card)) {
        fail(`${name(card)}: power/toughness covered`);
        break;
      }
    }
  }
  // every chip is inside the part of its card that is in sight
  for (const chip of document.querySelectorAll("[data-testid] .card:not(.is-tucked) .chip")) {
    const card = chip.closest(".card");
    const r = chip.getBoundingClientRect();
    const out = [
      [r.left + 2, r.top + r.height / 2],
      [r.right - 2, r.top + r.height / 2],
    ].some(([x, y]) => y < H && document.elementFromPoint(x, y)?.closest(".card") !== card);
    if (out) fail(`${name(card)}: chip "${chip.textContent}" covered`);
  }
  // and its power/toughness is in sight and clear of the name
  for (const stats of document.querySelectorAll("[data-testid] .card-tile .card-stats b")) {
    const card = stats.closest(".card");
    const plate = card.querySelector(".card-name");
    const r = stats.getBoundingClientRect();
    const p = plate?.getBoundingClientRect();
    if (p && r.left < p.right - 0.5 && p.left < r.right - 0.5 && r.top < p.bottom - 0.5 && p.top < r.bottom - 0.5) {
      fail(`${name(card)}: power/toughness on the name`);
    }
    if (card.classList.contains("is-tapped") && !card.closest("[data-squeezed]")) {
      const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      if (!hit || hit.closest(".card") !== card) fail(`${name(card)}: power/toughness covered`);
    }
  }
  seen.remove();
  // no name or power/toughness of an upright card on the table lies under another card
  for (const e of document.querySelectorAll("[data-testid$=-creatures]:not([data-squeezed]) .card:not(.is-tapped):not(.is-phased) > .card-stats b")) {
    const r = e.getBoundingClientRect();
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (hit && hit.closest(".card") !== e.closest(".card")) fail(`${name(e)}: power/toughness covered`);
  }
  return out;
}

let socket = null;
let sent = 0;
const waiting = new Map();
const errors = [];
const send = (method, params = {}) =>
  new Promise((done, fail) => {
    const id = ++sent;
    waiting.set(id, (m) => (m.error ? fail(new Error(m.error.message)) : done(m.result)));
    socket.send(JSON.stringify({ id, method, params }));
  });
const run = async (expression) => (await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true })).result.value;

let failures = 0;
try {
  launch();
  socket = await connect();
  socket.onmessage = (event) => {
    const message = JSON.parse(event.data);
    if (message.method === "Runtime.exceptionThrown") errors.push(message.params.exceptionDetails.exception?.description);
    waiting.get(message.id)?.(message);
  };
  await send("Runtime.enable");
  if (shots) mkdirSync(shots, { recursive: true });
  for (const size of (sizes || SIZES).split(/[ ,]+/)) {
    const [width, height] = size.split("x").map(Number);
    await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: Math.min(width, height) < 500 });
    const smallest = [];
    for (const board of (boards || BOARDS).split(/[ ,]+/)) {
      await send("Page.navigate", { url: `${base}/src/board/fixtures.html?board=${board}` });
      for (let i = 0; i < 100 && !(await run('!!document.querySelector("[data-testid=main-button]")')); i++) await sleep(100);
      // pictures are fetched one by one behind the API's rate limit
      for (let i = 0; i < 300 && !(await run("[...document.images].every((i) => i.complete)")); i++) await sleep(100);
      await sleep(150);
      if (shots) {
        const { data } = await send("Page.captureScreenshot", { format: "png" });
        writeFileSync(join(shots, `${size}-${board}.png`), Buffer.from(data, "base64"));
      }
      for (const font of Math.min(width, height) <= 600 ? ["", WIDE] : [""]) {
        if (font) {
          await run(`document.head.appendChild(document.createElement("style")).textContent = ${JSON.stringify(font)}`);
          await sleep(50);
        }
        const result = await run(`(${inspect})(${JSON.stringify(MUST)})`);
        smallest.push(result.small);
        failures += result.fails.length;
        for (const text of [...new Set(result.fails)]) console.log(`FAIL ${size} ${board}${font ? " wide font" : ""}: ${text}`);
      }
    }
    console.log(`${size}: smallest card ${Math.min(...smallest.filter(Boolean))} px wide`);
  }
  for (const error of errors) console.log(`page error: ${error}`);
  console.log(failures || errors.length ? `${failures} failures, ${errors.length} page errors` : "OK");
} finally {
  socket?.close();
  await stop();
}
process.exitCode = failures || errors.length ? 1 : 0;
