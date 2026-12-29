/* One way to drive a page in two engines: the Chromium the board check uses, and
 * Playwright's WebKit (the engine of the owner's iPhone) when ENGINE=webkit and
 * PLAYWRIGHT names an installed playwright package. WEBKIT may name the browser
 * when the package expects another build. */
/* global process, Buffer, URL, setTimeout */
/* global document, PointerEvent */
import { openBrowser } from "../board/browser.mjs";

/** `art(url)` answers a request for a card picture. */
export async function openDriver(url, art) {
  return process.env.ENGINE === "webkit" ? webkit(url, art) : chromium(url, art);
}

async function chromium(url, art) {
  const { base, send, run, errors, sleep, close, on } = await openBrowser(url);
  on("Fetch.requestPaused", async ({ requestId, request }) => {
    const { body, type } = await art(new URL(request.url));
    await send("Fetch.fulfillRequest", { requestId, responseCode: 200, responseHeaders: [{ name: "Content-Type", value: type }], body: Buffer.from(body).toString("base64") }).catch(() => {});
  });
  await send("Fetch.enable", { patterns: [{ urlPattern: "*/api/card-art*" }] });
  // CPU=6 runs the page six times slower, to find checks that only pass on a fast machine
  if (process.env.CPU) await send("Emulation.setCPUThrottlingRate", { rate: Number(process.env.CPU) });
  const mouse = (type, x, y) => send("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1 });
  const touch = (type, points) => send("Input.dispatchTouchEvent", { type, touchPoints: points });
  return {
    name: "chromium",
    base,
    run,
    errors,
    sleep,
    close,
    async resize(width, height, fingers = false) {
      await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: fingers && Math.min(width, height) < 500 });
      await send("Emulation.setTouchEmulationEnabled", { enabled: fingers });
    },
    goto: (to) => send("Page.navigate", { url: to }),
    shot: async () => Buffer.from((await send("Page.captureScreenshot", { format: "png" })).data, "base64"),
    move: (x, y) => mouse("mouseMoved", x, y),
    async click(x, y) {
      await mouse("mouseMoved", x, y);
      await mouse("mousePressed", x, y);
      await mouse("mouseReleased", x, y);
    },
    async tap(x, y) {
      await touch("touchStart", [{ x, y }]);
      await touch("touchEnd", []);
    },
    /** A finger put down, moved, and still resting until `lift`. */
    async drag(from, to) {
      await touch("touchStart", [from]);
      for (let i = 1; i <= 5; i++) await touch("touchMove", [{ x: from.x + ((to.x - from.x) * i) / 5, y: from.y + ((to.y - from.y) * i) / 5 }]);
    },
    lift: () => touch("touchEnd", []),
  };
}

async function webkit(url, art) {
  const { createRequire } = await import("node:module");
  const { createServer } = await import("vite");
  const playwright = createRequire(import.meta.url)(process.env.PLAYWRIGHT);
  let server = null;
  let base = url;
  if (url === "-") {
    server = await createServer({ logLevel: "silent", server: { host: "127.0.0.1", port: 0 } });
    await server.listen();
    base = `http://127.0.0.1:${server.httpServer.address().port}`;
  }
  const browser = await playwright.webkit.launch(process.env.WEBKIT ? { executablePath: process.env.WEBKIT } : {});
  const errors = [];
  let context = null;
  let page = null;
  let held = { x: 0, y: 0 };
  // Playwright's WebKit taps but has no finger to drag: the drag is made of events
  const finger = (type, at) =>
    page.evaluate(
      ([type, at]) => document.elementFromPoint(at.x, at.y)?.dispatchEvent(new PointerEvent(type, { bubbles: true, pointerType: "touch", pointerId: 7, isPrimary: true, clientX: at.x, clientY: at.y, button: 0 })),
      [type, at],
    );
  return {
    name: "webkit",
    base,
    errors,
    sleep: (ms) => new Promise((done) => setTimeout(done, ms)),
    run: (expression) => page.evaluate(expression),
    async resize(width, height, fingers = false, turned = false) {
      if (turned) return page.setViewportSize({ width, height });
      await context?.close();
      context = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: fingers ? 3 : 1, hasTouch: fingers, isMobile: fingers && Math.min(width, height) < 500 });
      page = await context.newPage();
      page.on("pageerror", (error) => errors.push(String(error)));
      await page.route("**/api/card-art*", async (route) => {
        const { body, type } = await art(new URL(route.request().url()));
        await route.fulfill({ body, contentType: type }).catch(() => {});
      });
    },
    goto: (to) => page.goto(to),
    shot: () => page.screenshot(),
    move: (x, y) => page.mouse.move(x, y),
    click: (x, y) => page.mouse.click(x, y),
    tap: (x, y) => page.touchscreen.tap(x, y),
    async drag(from, to) {
      await finger("pointerdown", from);
      for (let i = 1; i <= 5; i++) await finger("pointermove", { x: from.x + ((to.x - from.x) * i) / 5, y: from.y + ((to.y - from.y) * i) / 5 });
      held = to;
    },
    lift: () => finger("pointerup", held),
    async close() {
      await browser.close();
      await server?.close();
    },
  };
}
