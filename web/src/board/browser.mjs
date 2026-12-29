/* A dev server and a headless Chromium already on the machine (CHROME_BIN,
 * Playwright's cache, or an installed Chrome), driven over the DevTools protocol.
 * Shared by the browser checks. */
/* global process, fetch, WebSocket, setTimeout */
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readdirSync, rmSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { join } from "node:path";
import { createServer } from "vite";

/** `url` "-" starts its own dev server. */
export async function openBrowser(url) {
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

  const profile = mkdtempSync(join(tmpdir(), "board-check-"));
  const port = 9400 + (process.pid % 500);
  const browser = spawn(chromium(), [`--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, "--headless", "--hide-scrollbars", ...(process.env.CI ? ["--no-sandbox"] : []), "about:blank"], { stdio: "ignore" });
  const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

  async function connect() {
    for (let i = 0; i < 100; i++) {
      try {
        const target = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find((t) => t.type === "page");
        if (target) {
          const socket = new WebSocket(target.webSocketDebuggerUrl);
          await new Promise((done, fail) => {
            socket.onopen = done;
            socket.onerror = fail;
          });
          return socket;
        }
      } catch {
        /* not up yet */
      }
      await sleep(100);
    }
    throw new Error("Chromium did not answer");
  }

  const socket = await connect();
  let sent = 0;
  const waiting = new Map();
  const errors = [];
  const listeners = new Map();
  socket.onmessage = (event) => {
    const message = JSON.parse(event.data);
    if (message.method === "Runtime.exceptionThrown") errors.push(message.params.exceptionDetails.exception?.description);
    waiting.get(message.id)?.(message);
    listeners.get(message.method)?.(message.params);
  };
  const send = (method, params = {}) =>
    new Promise((done, fail) => {
      const id = ++sent;
      waiting.set(id, (m) => (m.error ? fail(new Error(m.error.message)) : done(m.result)));
      socket.send(JSON.stringify({ id, method, params }));
    });
  const run = async (expression) => (await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true })).result.value;

  await send("Runtime.enable");
  return {
    base,
    send,
    run,
    errors,
    on: (method, listener) => listeners.set(method, listener),
    sleep,
    async close() {
      socket.close();
      browser.kill();
      await server?.close();
      await sleep(500);
      rmSync(profile, { recursive: true, force: true, maxRetries: 5 });
    },
  };
}
