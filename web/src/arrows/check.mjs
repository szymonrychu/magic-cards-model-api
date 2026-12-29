/* The arrows, the stack panel, the large spell, aiming and motion in a real
 * browser: every arrow starts and ends where it should and lies over no life
 * total or count, the panel covers no card an arrow is about, and a burst ends
 * right.
 *
 *   node src/arrows/check.mjs [url] [shot-dir] [WxH,...]
 *
 * With no url (or "-") it starts its own dev server. ENGINE=webkit runs it in
 * Playwright's WebKit with touch (see driver.mjs). INSETS=top,right,bottom,left
 * puts in test values for the safe areas of a phone. CPU=6 slows Chromium's
 * page six times. Frame times of the burst are printed, not judged: machines
 * differ. */
/* global process, console */
/* global document, innerWidth, innerHeight, getComputedStyle, window, performance, addEventListener */
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { openDriver } from "./driver.mjs";

const SIZES = "390x844 844x390 768x1024 1024x768 1280x720 2560x1440 5120x2880";
const SCENES = { targets: 2, graveyard: 1, counter: 2, blocks: 3, crowded: 10, players: 6, aim: 1, aimhand: 1, asked: 2, big: 2 };
const [url = "-", shots, sizes] = process.argv.slice(2);

/** Stand-ins for card pictures; the large ones can be held back. */
let held = null;
let letGo = () => {};
const holdLarge = () => (held = new Promise((done) => (letGo = () => ((held = null), done()))));
async function art(at) {
  const size = at.searchParams.get("size") ?? "normal";
  if (size === "large" && held) await held;
  const [w, h] = size === "art_crop" ? [626, 457] : [488, 680];
  const name = (at.searchParams.get("name") ?? "").replace(/[<&]/g, "");
  return {
    type: "image/svg+xml",
    body: `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}"><rect width="${w}" height="${h}" rx="24" fill="${size === "art_crop" ? "#4d6a7a" : "#b9b09a"}"/><text x="30" y="70" font-size="44" font-family="sans-serif">${name}</text></svg>`,
  };
}

const driver = await openDriver(url, art);
const { base, run, errors, sleep } = driver;
const fingers = driver.name === "webkit";

/** Runs in the page: each arrow against the rectangles of its two ends, and
 * against every life total and count. */
function measure() {
  const out = [];
  const you = "You";
  const side = (player) => (player === you ? "my" : "opp");
  const find = (key) => {
    if (key.includes(":")) {
      const [player, pile] = key.split(":");
      return document.querySelector(`[data-testid="${side(player)}-${pile}"]`);
    }
    if (key === "You" || key === "Them") return document.querySelector(`[data-testid="${side(key)}-life"]`);
    const row = document.querySelector(`[data-stack-row="${key}"]`);
    return (
      document.querySelector(`[data-big-spell="${key}"]`) ??
      (row && !row.offsetWidth ? document.querySelector("[data-stack-head], [data-stack-folded]") : row) ??
      document.querySelector(`.zone [data-card-id="${key}"]`)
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
  const onBorder = ([x, y], r) => inside([x, y], r) && Math.min(x - r.left, r.right - x, y - r.top, r.bottom - y) <= 3;
  const texts = [...document.querySelectorAll(".panel .life, .panel .pile > span")].map((e) => ({ name: e.closest("[data-testid]").dataset.testid, r: e.getBoundingClientRect() }));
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
    else if (target && (to.includes(":") || to === "You" || to === "Them")) {
      if (!onBorder(tip, rect(target))) fails.push(`does not end on the border of its target: ${tip}`);
    } else if (target && !inside(tip, rect(target))) fails.push(`ends off its target at ${tip}`);
    const shapes = [...g.querySelectorAll("polygon, ellipse")].filter((shape) => !shape.closest(".ar-shadow"));
    const svg = g.ownerSVGElement;
    for (const { name, r } of texts) {
      let over = false;
      for (let x = r.left + 0.5; x < r.right && !over; x += 2) {
        for (let y = r.top + 0.5; y < r.bottom && !over; y += 2) {
          const point = svg.createSVGPoint();
          point.x = x;
          point.y = y;
          over = shapes.some((shape) => shape.isPointInFill(point));
        }
      }
      if (over) fails.push(`lies over the text of ${name}`);
    }
    out.push({ from, to, kind: g.getAttribute("class"), fails });
  }
  return out;
}

/** Runs in the page: what the stack panel lies on that it must not. */
function panelFaults() {
  const panel = document.querySelector("[data-testid=stack-panel]");
  if (!panel) return [];
  const p = panel.getBoundingClientRect();
  const out = [];
  const meets = (r) => r.width && p.left < r.right - 1 && p.right > r.left + 1 && p.top < r.bottom - 1 && p.bottom > r.top + 1;
  const keys = new Set([...document.querySelectorAll(".arrow-layer g.ar")].flatMap((g) => [g.dataset.from, g.dataset.to]));
  for (const card of document.querySelectorAll(".zone [data-card-id]")) {
    if (keys.has(card.dataset.cardId) && meets(card.getBoundingClientRect())) out.push(`covers ${card.getAttribute("aria-label").slice(0, 30)}`);
  }
  for (const e of document.querySelectorAll(".panel .life, .panel .pile")) if (meets(e.getBoundingClientRect())) out.push(`covers ${e.dataset.testid}`);
  const safe = getComputedStyle(document.querySelector(".game-page > .safe-probe"));
  const edge = (side) => parseFloat(safe[side]) || 0;
  if (p.left < edge("paddingLeft") - 1 || p.top < edge("paddingTop") - 1 || p.right > innerWidth - edge("paddingRight") + 1 || p.bottom > innerHeight - edge("paddingBottom") + 1) {
    out.push("leaves the safe screen");
  }
  // it and an open question are both in reach
  const reach = (element) => {
    const r = element.getBoundingClientRect();
    return element.contains(document.elementFromPoint(r.left + Math.min(12, r.width / 2), r.top + r.height / 2));
  };
  if (!reach(panel.querySelector("header b") ?? panel)) out.push("has its head covered");
  const question = document.querySelector(".dock > *");
  if (question && meets(question.getBoundingClientRect())) out.push("lies on the question");
  return out;
}

const until = async (expression, ms = 5000) => {
  for (let i = 0; i < ms / 50; i++) {
    if (await run(expression)) return true;
    await sleep(50);
  }
  return false;
};
/** What `read` still finds wrong once it has had 5 s to come right. */
const settled = async (read) => {
  const end = Date.now() + 5000;
  let faults = await read();
  while (faults.length && Date.now() < end) {
    await sleep(50);
    faults = await read();
  }
  return faults;
};
const arrowFaults = async () => (await run(`(${measure})()`)).flatMap((a) => a.fails.map((text) => `${a.from} > ${a.to}: ${text}`));
const panel = () => run(`(${panelFaults})()`);
const shot = async (name) => {
  if (!shots) return;
  writeFileSync(join(shots, `${fingers ? "webkit-" : ""}${name}.png`), await driver.shot());
};

let failures = 0;
const fail = (text) => {
  failures++;
  console.log(`FAIL ${text}`);
};

async function open(scene) {
  const insets = process.env.INSETS ? `&insets=${process.env.INSETS}` : "";
  await driver.goto(`${base}/src/arrows/fixtures.html?scene=${scene}${insets}`);
  if (!(await until('!!document.querySelector("[data-testid=main-button]")', 15000))) fail(`${scene}: no board`);
  await until("[...document.images].every((i) => i.complete)", 30000);
}

/** Runs in the page: keeps what the page got and did during a cast, to print
 * when the cast fails. Listeners are passive and change nothing. */
function record() {
  const log = (window.castLog = []);
  const name = (e) => (e?.closest ? `${e.tagName.toLowerCase()}.${String(e.getAttribute("class") ?? "").trim().replace(/ +/g, ".")}${e.closest("[data-card-id]") ? `#${e.closest("[data-card-id]").dataset.cardId}` : ""}` : String(e));
  const state = () => {
    const main = document.querySelector("[data-testid=main-button]");
    const page = document.querySelector(".game-page");
    const marked = [...document.querySelectorAll(".card.is-candidate, .card.is-chosen")].map((c) => c.dataset.cardId);
    return `aiming=${page.classList.contains("is-aiming")} raised=${!!document.querySelector(".has-raised")} marked=${marked} main="${main?.textContent}" disabled=${main?.disabled}`;
  };
  const add = (text) => log.push(`${Math.round(performance.now())} ${text}`);
  window.castNote = (text) => add(`-- ${text}: ${state()}`);
  for (const type of ["pointerdown", "pointerup", "pointercancel", "touchstart", "touchend", "touchcancel", "mousedown", "click", "contextmenu"]) {
    addEventListener(type, (e) => add(`${type} at=${Math.round(e.timeStamp)} ${Math.round(e.clientX ?? e.changedTouches?.[0]?.clientX)},${Math.round(e.clientY ?? e.changedTouches?.[0]?.clientY)} ${name(e.target)}${type === "pointerdown" || type === "click" ? ` ${state()}` : ""}`), { capture: true, passive: true });
  }
  // a click that reaches here was not stopped on the way
  addEventListener("click", () => add(`click passed through: ${state()}`), { passive: true });
  const send = window.fetch;
  window.fetch = (url, init) => {
    if (init?.method === "POST") add(`POST ${url} ${init.body}`);
    return send(url, init);
  };
}

/** A targeted spell cast from the hand: an arrow from the card to the mouse or
 * finger, snapping to what may be chosen, and the cast sent with that target. */
async function castAndAim(size, width, height, finger) {
  const how = `${size} cast by ${finger ? "finger" : "mouse"}`;
  await driver.resize(width, height, finger);
  await open("cast");
  await run(`(${record})()`);
  const middle = (selector) => run(`(() => { const e = document.querySelector(${JSON.stringify(selector)}); if (!e) return null; const r = e.getBoundingClientRect(); return { x: r.x + Math.min(r.width / 2, 20), y: r.y + Math.min(r.height / 2, 20) }; })()`);
  const card = await middle("[data-testid=my-hand] .card");
  const cardId = await run('document.querySelector("[data-testid=my-hand] .card").dataset.cardId');
  const goal = await run('(() => { const c = [...document.querySelectorAll("[data-testid=opp-creatures] .card")].find((e) => e.getAttribute("aria-label").startsWith("Typhoid")); const r = c.getBoundingClientRect(); return { id: c.dataset.cardId, x: r.x + r.width / 2, y: r.y + r.height / 2 }; })()');
  const press = (at) => (finger ? driver.tap(at.x, at.y) : driver.click(at.x, at.y));
  await press(card);
  // a finger's first tap raises the card, the second plays it
  if (finger) {
    if (!(await until('!!document.querySelector("[data-testid=my-hand].has-raised")'))) fail(`${how}: the first tap did not raise the card`);
    await press(await middle(`[data-testid=my-hand] [data-card-id="${cardId}"]`));
  }
  if (!(await until('!!document.querySelector(".game-page.is-aiming")'))) return fail(`${how}: no target was asked for`);
  for (const text of await settled(panel)) fail(`${how}: the stack panel ${text}`);
  // somewhere between the card and the target, then on the target
  const half = { x: (card.x + goal.x) / 2, y: (card.y + goal.y) / 2 };
  const aimedAt = () =>
    run(`(() => { const g = [...document.querySelectorAll(".arrow-layer g.ar")].find((e) => e.dataset.from === ${JSON.stringify(cardId)}); return g ? { to: g.dataset.to } : null; })()`);
  // further than a tap's slop: a finger resting after less is a long press on a slow machine
  if (finger) await driver.drag(half, { x: half.x + 40, y: half.y });
  else await driver.move(half.x, half.y);
  if ((await settled(async () => ((await aimedAt()) ? [] : [1]))).length) fail(`${how}: no arrow follows`);
  if (finger) {
    await driver.lift();
    await driver.drag(half, goal);
  } else await driver.move(goal.x, goal.y);
  let snapped;
  await settled(async () => ((snapped = await aimedAt())?.to === goal.id ? [] : [1]));
  if (snapped?.to !== goal.id) fail(`${how}: did not snap: ${JSON.stringify(snapped)}`);
  await shot(`${size}-cast-${finger ? "finger" : "mouse"}`);
  if (finger) {
    await driver.lift();
    if ((await settled(async () => ((await aimedAt()) ? [1] : []))).length) fail(`${how}: the arrow stayed after the finger left`);
  }
  await run(`window.castNote("press on the target at ${goal.x},${goal.y}")`);
  await press(goal);
  if (!(await until(`window.scene.posts.some((p) => p.path.endsWith("actions/cast") && !p.body.dry_run && p.body.targets?.includes(${JSON.stringify(goal.id)}))`))) {
    await run('window.castNote("gave up")');
    fail(`${how}: the cast was not sent: ${await run("JSON.stringify(window.scene.posts)")}\n  ${await run('window.castLog.join("\\n  ")')}`);
  }
}

try {
  if (shots) mkdirSync(shots, { recursive: true });
  for (const size of (sizes || SIZES).split(/[ ,]+/)) {
    const [width, height] = size.split("x").map(Number);
    await driver.resize(width, height, fingers);
    const counts = [];
    for (const [scene, expected] of Object.entries(SCENES)) {
      await open(scene);
      if (scene.startsWith("aim")) {
        const at = await run(`(() => { const r = [...document.querySelectorAll('[data-testid=opp-creatures] .card')].find((c) => c.getAttribute('aria-label').startsWith('Typhoid')).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()`);
        await driver.move(at[0], at[1]);
        if (!(await until('!!document.querySelector(".is-snapped")'))) fail(`${size} ${scene}: did not snap`);
      }
      if (scene === "big") {
        holdLarge();
        await open(scene);
        await run("window.scene.show({ stack: window.scene.board().next })");
        const shown = 'document.querySelector("[data-testid=big-spell]")?.style.visibility === "visible"';
        if (!(await until(shown))) fail(`${size} big: not shown`);
        const words = await run('document.querySelector("[data-testid=big-spell]").innerText');
        if (!words.includes("Night Verdict") || !words.includes("Destroy target creature")) fail(`${size} big: nothing to read: ${words}`);
        await sleep(200);
        await shot(`${size}-big-waiting`);
        letGo();
        if (!(await until('!!document.querySelector(".big-picture.is-ready")'))) fail(`${size} big: the large picture did not take over`);
        await shot(`${size}-big`);
        for (const text of await settled(arrowFaults)) fail(`${size} big ${text}`);
        if (!(await until('!document.querySelector("[data-testid=big-spell]")', 3000))) fail(`${size} big: stayed`);
        // tapped, it stays
        await open(scene);
        await run("window.scene.show({ stack: window.scene.board().next })");
        await until(shown);
        await run('document.querySelector("[data-testid=big-spell]").click()');
        await sleep(2000);
        if (!(await run('!!document.querySelector("[data-testid=big-spell]")'))) fail(`${size} big: left after a tap`);
        await run('document.querySelector("[data-testid=big-spell]").click()');
      }
      let arrows = [];
      const faults = await settled(async () => {
        arrows = await run(`(${measure})()`);
        return [
          ...(await panel()).map((text) => `: the stack panel ${text}`),
          ...(arrows.length === expected ? [] : [`: ${arrows.length} arrows, not ${expected}`]),
          ...arrows.flatMap((a) => a.fails.map((text) => ` ${a.from} > ${a.to}: ${text}`)),
        ];
      });
      for (const text of faults) fail(`${size} ${scene}${text}`);
      counts.push(`${scene} ${arrows.length}`);
      if (scene !== "big") await shot(`${size}-${scene}`);
      if (scene === "blocks") {
        // two blocks set, the pointer still on the last blocker
        await run('window.scene.show({ pending_decision: { kind: "declare_blockers", player: "You", generation: 1 } })');
        if (!(await until('[...document.querySelectorAll("button")].some((b) => b.textContent === "No block")'))) fail(`${size} blocks: blocks were not asked for`);
        const card = (side, name) => run(`(() => { const r = [...document.querySelectorAll('[data-testid=${side}-creatures] .card')].find((c) => c.getAttribute('aria-label').startsWith('${name}')).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()`);
        for (const [blocker, attacker] of [["Grizzly", "Air Elemental"], ["Serra", "Frost Titan"]]) {
          // the blocker first, and each tap has shown before the next
          for (const [side, name, shows] of [["my", blocker, "is-chosen"], ["opp", attacker, "is-blocking"]]) {
            const at = await card(side, name);
            await (fingers ? driver.tap(...at) : driver.click(...at));
            const marked = `[...document.querySelectorAll('[data-testid=my-creatures] .card')].some((c) => c.getAttribute('aria-label').startsWith('${blocker}') && c.classList.contains('${shows}'))`;
            if (!(await until(marked))) fail(`${size} blocks: the tap on ${name} did not show`);
          }
        }
        if (!fingers) await driver.move(...(await card("my", "Serra")));
        let shown;
        await settled(async () => {
          shown = await run('[document.querySelectorAll(".ar").length, document.querySelectorAll(".ar.dim").length]');
          return shown[0] < 2 || shown[1] ? [1] : [];
        });
        if (shown[0] < 2 || shown[1]) fail(`${size} blocks set: ${shown[0]} arrows, ${shown[1]} dimmed`);
        await shot(`${size}-blocks-set`);
      }
      if (scene === "crowded") {
        const at = await run('(() => { const r = document.querySelector("[data-testid=opp-life]").getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()');
        await driver.move(at[0], at[1]);
        const lit = await run('[document.querySelectorAll(".ar.hi").length, document.querySelectorAll(".ar.dim").length]');
        if (lit[0] !== 1 || lit[1] !== 9) fail(`${size} crowded: pointing at a player lights ${lit}`);
        await driver.move(1, 1);
        // turned on its side, the arrows follow their cards; test insets are of one side only
        if (!process.env.INSETS) {
          const place = 'JSON.stringify(document.querySelector(".zone [data-card-id]").getBoundingClientRect())';
          const before = await run(place);
          await driver.resize(height, width, fingers, true);
          // until the cards have moved, the old arrows would still fit them
          if (!(await until(`${place} !== ${JSON.stringify(before)}`))) fail(`${size} turned: the board did not lay itself out again within 5 s`);
          for (const text of await settled(arrowFaults)) fail(`${size} turned, 5 s on: ${text}`);
          await driver.resize(width, height, fingers, true);
        }
      }
    }
    for (const finger of [false, true]) await castAndAim(size, width, height, finger);
    console.log(`${size}: ${counts.join(", ")}`);
    await driver.resize(width, height, fingers);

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
      const busy = () => document.querySelector(".motion-flight").childElementCount || document.getAnimations().length || document.querySelector("[data-testid$=-creatures] .card, [data-testid$=-lands] .card, .arrow-layer g.ar");
      for (const end = performance.now() + 5000; busy() && performance.now() < end; ) await wait(50);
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
      const cards = () => !!document.querySelector("[data-testid$=-creatures] .card, [data-testid$=-lands] .card");
      const until = async (done) => { for (const end = performance.now() + 5000; !done() && performance.now() < end; ) await new Promise((next) => setTimeout(next, 20)); };
      const wipe = async () => {
        window.scene.show({ battlefield: window.scene.cards, graveyards: {} });
        await until(cards);
        window.scene.show({ battlefield: [], graveyards: { You: window.scene.cards } });
        // what flies, flies from the moment the cards are gone
        await until(() => !cards());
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
  await driver.close();
}
process.exitCode = failures || errors.length ? 1 : 0;
