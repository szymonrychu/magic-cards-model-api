/* The arrows in a real browser: every arrow of every scene starts on its source
 * and ends on its target, the large spell and motion work, and a burst ends right.
 *
 *   node src/arrows/check.mjs [url] [shot-dir] [WxH,...]
 *
 * With no url (or "-") it starts its own dev server. Frame times of the burst are
 * printed, not judged: machines differ. */
/* global process, console, Buffer */
/* global document */
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { openBrowser } from "../board/browser.mjs";

const SIZES = "390x844 844x390 768x1024 1024x768 1280x720 2560x1440 5120x2880";
const SCENES = { targets: 2, graveyard: 1, counter: 2, blocks: 3, crowded: 10, aim: 1, aimhand: 1, big: 2 };
const [url = "-", shots, sizes] = process.argv.slice(2);
const { base, send, run, errors, sleep, close } = await openBrowser(url);

/** Runs in the page: each arrow against the rectangles of its two ends. */
function measure() {
  const out = [];
  const you = "You";
  const find = (key) => {
    if (key.includes(":")) {
      const [player, pile] = key.split(":");
      return document.querySelector(`[data-testid="${player === you ? "my" : "opp"}-${pile}"]`);
    }
    return (
      document.querySelector(`[data-big-spell="${key}"]`) ??
      document.querySelector(`[data-stack-row="${key}"]`) ??
      document.querySelector(`.zone [data-card-id="${key}"]`) ??
      document.querySelector(`[data-player="${key}"]`)
    );
  };
  const rect = (element) => {
    const r = element.getBoundingClientRect();
    const clip = element.closest(".stack-panel ol, .hand-half")?.getBoundingClientRect();
    if (!clip) return r;
    // a row scrolled out of the list is met at the list's edge
    const top = Math.min(Math.max(r.top, clip.top), clip.bottom - 2);
    return { left: r.left, right: r.right, top, bottom: Math.max(Math.min(r.bottom, clip.bottom), top + 2) };
  };
  const inside = ([x, y], r) => x >= r.left - 2 && x <= r.right + 2 && y >= r.top - 2 && y <= r.bottom + 2;
  for (const g of document.querySelectorAll(".arrow-layer g.ar")) {
    const { from, to } = g.dataset;
    const tail = g.dataset.tail.split(",").map(Number);
    const tip = g.dataset.tip.split(",").map(Number);
    const source = find(from);
    const target = to && find(to);
    const fails = [];
    if (!source) fails.push("no source element");
    else if (!inside(tail, rect(source))) fails.push(`starts off its source at ${tail}`);
    if (to && !target) fails.push("no target element");
    else if (target && !inside(tip, rect(target))) fails.push(`ends off its target at ${tip}`);
    out.push({ from, to, kind: g.getAttribute("class"), fails });
  }
  return out;
}

const until = async (expression, ms = 5000) => {
  for (let i = 0; i < ms / 50; i++) {
    if (await run(expression)) return true;
    await sleep(50);
  }
  return false;
};
const shot = async (name) => {
  if (!shots) return;
  const { data } = await send("Page.captureScreenshot", { format: "png" });
  writeFileSync(join(shots, `${name}.png`), Buffer.from(data, "base64"));
};
const mouse = (type, x, y) => send("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1 });

let failures = 0;
const fail = (text) => {
  failures++;
  console.log(`FAIL ${text}`);
};

async function open(scene) {
  await send("Page.navigate", { url: `${base}/src/arrows/fixtures.html?scene=${scene}` });
  if (!(await until('!!document.querySelector("[data-testid=main-button]")', 15000))) fail(`${scene}: no board`);
  await until("[...document.images].every((i) => i.complete)", 30000);
}

try {
  if (shots) mkdirSync(shots, { recursive: true });
  for (const size of (sizes || SIZES).split(/[ ,]+/)) {
    const [width, height] = size.split("x").map(Number);
    await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
    const counts = [];
    for (const [scene, expected] of Object.entries(SCENES)) {
      await open(scene);
      if (scene.startsWith("aim")) {
        const at = await run(`(() => { const r = [...document.querySelectorAll('[data-testid=opp-creatures] .card')].find((c) => c.getAttribute('aria-label').startsWith('Typhoid')).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()`);
        await mouse("mouseMoved", at[0], at[1]);
        if (!(await until('!!document.querySelector(".is-snapped")'))) fail(`${size} ${scene}: did not snap`);
      }
      if (scene === "big") {
        await run("window.scene.show({ stack: window.scene.board().next })");
        if (!(await until('document.querySelector("[data-testid=big-spell]")?.style.visibility === "visible"'))) fail(`${size} big: not shown`);
        await sleep(200);
        await shot(`${size}-big`);
        const arrows = await run(`(${measure})()`);
        for (const a of arrows) for (const text of a.fails) fail(`${size} big ${a.from} > ${a.to}: ${text}`);
        if (!(await until('!document.querySelector("[data-testid=big-spell]")', 3000))) fail(`${size} big: stayed`);
        // tapped, it stays
        await open(scene);
        await run("window.scene.show({ stack: window.scene.board().next })");
        await until('document.querySelector("[data-testid=big-spell]")?.style.visibility === "visible"');
        await run('document.querySelector("[data-testid=big-spell]").click()');
        await sleep(2000);
        if (!(await run('!!document.querySelector("[data-testid=big-spell]")'))) fail(`${size} big: left after a tap`);
        await run('document.querySelector("[data-testid=big-spell]").click()');
        await sleep(100);
      }
      await sleep(150);
      const arrows = await run(`(${measure})()`);
      if (arrows.length !== expected) fail(`${size} ${scene}: ${arrows.length} arrows, not ${expected}`);
      for (const a of arrows) for (const text of a.fails) fail(`${size} ${scene} ${a.from} > ${a.to}: ${text}`);
      counts.push(`${scene} ${arrows.length}`);
      if (scene !== "big") await shot(`${size}-${scene}`);
      if (scene === "crowded") {
        const at = await run('(() => { const r = document.querySelector("[data-testid=opp-life]").getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()');
        await mouse("mouseMoved", at[0], at[1]);
        const lit = await run('[document.querySelectorAll(".ar.hi").length, document.querySelectorAll(".ar.dim").length]');
        if (lit[0] !== 1 || lit[1] !== 9) fail(`${size} crowded: pointing at a player lights ${lit}`);
        await mouse("mouseMoved", 1, 1);
        // turned on its side, the arrows follow their cards
        await send("Emulation.setDeviceMetricsOverride", { width: height, height: width, deviceScaleFactor: 1, mobile: false });
        await sleep(400);
        for (const a of await run(`(${measure})()`)) for (const text of a.fails) fail(`${size} turned ${a.from} > ${a.to}: ${text}`);
        await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
      }
    }
    console.log(`${size}: ${counts.join(", ")}`);

    // thirty tokens arrive, then everything dies at once, with motion on
    await open("targets");
    await run('localStorage.setItem("mcm.motion", "normal")');
    const burst = await run(`(async () => {
      const board = window.scene.board();
      const token = window.scene.cards.find((c) => c.name === "Grizzly Bears");
      const tokens = Array.from({ length: 30 }, (_, i) => ({ ...token, id: "t" + i }));
      const frames = [];
      let last = performance.now();
      let on = true;
      const tick = (now) => { frames.push(now - last); last = now; if (on) requestAnimationFrame(tick); };
      requestAnimationFrame(tick);
      let most = 0;
      const wait = async (ms) => { for (const end = performance.now() + ms; performance.now() < end; ) { most = Math.max(most, document.querySelector(".motion-flight").childElementCount); await new Promise(requestAnimationFrame); } };
      window.scene.show({ stack: [], battlefield: [...board.battlefield, ...tokens] }, tokens.map((t) => ({ type: "created", card: { id: t.id } })));
      await wait(900);
      window.scene.show({ battlefield: [], graveyards: { You: board.battlefield.filter((c) => c.controller === "You").concat(tokens), Them: board.battlefield.filter((c) => c.controller === "Them") } });
      await wait(1500);
      on = false;
      frames.sort((a, b) => a - b);
      return {
        most,
        frames: frames.length,
        median: frames[frames.length >> 1].toFixed(1),
        p95: frames[Math.floor(frames.length * 0.95)].toFixed(1),
        worst: frames.at(-1).toFixed(1),
        left: document.querySelector(".motion-flight").childElementCount,
        running: document.getAnimations().length,
        cards: document.querySelectorAll("[data-testid$=-creatures] .card, [data-testid$=-lands] .card").length,
        arrows: document.querySelectorAll(".arrow-layer g.ar").length,
      };
    })()`);
    // a press ends what is running; with no setting an automated browser has no motion
    const pressed = await run(`(async () => {
      const board = window.scene.board();
      const wipe = async () => {
        window.scene.show({ battlefield: window.scene.cards, graveyards: {} });
        await new Promise((done) => setTimeout(done, 700));
        window.scene.show({ battlefield: [], graveyards: { You: window.scene.cards } });
        await new Promise((done) => setTimeout(done, 80));
        return document.querySelector(".motion-flight").childElementCount;
      };
      const before = await wipe();
      dispatchEvent(new KeyboardEvent("keydown", { key: "x" }));
      const after = document.querySelector(".motion-flight").childElementCount;
      await new Promise((done) => setTimeout(done, 700));
      localStorage.removeItem("mcm.motion");
      return { before, after, automated: await wipe(), board: !!board };
    })()`);
    if (!pressed.before || pressed.after || pressed.automated) fail(`${size} press or setting: ${JSON.stringify(pressed)}`);
    if (!burst.most) fail(`${size} burst: nothing flew`);
    if (burst.left || burst.running || burst.cards || burst.arrows) fail(`${size} burst did not end right: ${JSON.stringify(burst)}`);
    console.log(`${size} burst: ${burst.most} flying at most, ${burst.frames} frames, median ${burst.median} ms, p95 ${burst.p95} ms, worst ${burst.worst} ms`);
  }
  for (const error of errors) console.log(`page error: ${error}`);
  console.log(failures || errors.length ? `${failures} failures, ${errors.length} page errors` : "OK");
} finally {
  await close();
}
process.exitCode = failures || errors.length ? 1 : 0;
