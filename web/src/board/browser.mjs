/* A dev server and a headless Chromium already on the machine (CHROME_BIN,
 * Playwright's cache, or an installed Chrome), driven over the DevTools protocol.
 * Shared by the browser checks. */
/* global process, fetch, WebSocket, setTimeout, AbortSignal */
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync } from "node:fs";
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

  let socket;
  try {
    launch();
    socket = await connect();
  } catch (error) {
    await stop();
    throw error;
  }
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
      await stop();
    },
  };
}
