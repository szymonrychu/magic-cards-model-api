"""Start and stop the local api and a headless Chromium that is already installed."""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
RUN = REPO / ".play"
PORT = int(os.environ.get("PLAY_PORT", "8137"))
CDP_PORT = int(os.environ.get("PLAY_CDP_PORT", "9337"))
BASE = f"http://127.0.0.1:{PORT}"
CDP = f"http://127.0.0.1:{CDP_PORT}"
#: The whole environment of the api: no credentials, and no `claude` on PATH,
#: so a lobby game can never start a real AI seat.
API_PATH = "/usr/bin:/bin"

_BINARIES = (
    "chromium_headless_shell-*/*/chrome-headless-shell",
    "chromium_headless_shell-*/*/headless_shell",
    "chromium-*/chrome-linux*/chrome",
    "chromium-*/chrome-mac*/*.app/Contents/MacOS/*",
)


def chromium() -> str:
    override = os.environ.get("CHROME_BIN")
    if override:
        if Path(override).is_file():
            return override
        sys.exit(f"CHROME_BIN={override} is not a file")
    roots = [
        os.environ.get("PLAYWRIGHT_BROWSERS_PATH"),
        str(Path.home() / "Library/Caches/ms-playwright"),
        str(Path.home() / ".cache/ms-playwright"),
    ]
    for root in filter(None, roots):
        for pattern in _BINARIES:
            found = sorted(Path(root).glob(pattern))
            if found:
                return str(found[-1])
    sys.exit(
        "No Chromium found. Set CHROME_BIN to a Chrome or Chromium binary, "
        "or use a machine where Playwright's browser cache exists. Nothing is installed for you."
    )


def spawn(name: str, command: list[str]) -> None:
    home = RUN / "home"
    home.mkdir(parents=True, exist_ok=True)
    env = {"PATH": API_PATH, "HOME": str(home), "MCM_CACHE_DIR": str(RUN / "cache")}
    with (RUN / f"{name}.log").open("w") as log:
        process = subprocess.Popen(
            command,
            cwd=REPO,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    (RUN / f"{name}.pid").write_text(str(process.pid))


#: What the command line of each process we start contains. A pid file can outlive
#: its process (a reboot), and the number may since belong to something else.
_OURS = {
    "api": "-m uvicorn magic_cards_model_api.main:app",
    "chrome": f"--user-data-dir={RUN / 'profile'}",
    "opponent": "-m scripts.play.opponent",
}


def stop(name: str) -> None:
    pidfile = RUN / f"{name}.pid"
    if not pidfile.exists():
        return
    pid = int(pidfile.read_text())
    command = subprocess.run(
        ["ps", "-ww", "-o", "command=", "-p", str(pid)], capture_output=True, text=True
    ).stdout
    if _OURS[name] in command:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(pid, signal.SIGTERM)
    pidfile.unlink(missing_ok=True)


def answers(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=2):
            return True
    except OSError:
        return False


def _wait(url: str, name: str) -> None:
    for _ in range(300):
        if answers(url):
            return
        time.sleep(0.2)
    sys.exit(f"{name} did not answer at {url}, see {RUN / (name + '.log')}")


def up() -> bool:
    """Start what is not running yet. True when something was started."""
    if not (REPO / "web" / "dist" / "index.html").is_file():
        sys.exit("the page is not built, run `mise run web:build` first")
    started = False
    if not (RUN / "api.pid").exists() or not answers(f"{BASE}/api/health"):
        stop("api")
        if answers(f"{BASE}/api/health"):
            sys.exit(f"port {PORT} is already in use by another server, set PLAY_PORT")
        assert shutil.which("claude", path=API_PATH) is None
        spawn(
            "api",
            [sys.executable, "-m", "uvicorn", "magic_cards_model_api.main:app"]
            + ["--host", "127.0.0.1", "--port", str(PORT)],
        )
        _wait(f"{BASE}/api/health", "api")
        started = True
    if not (RUN / "chrome.pid").exists() or not answers(f"{CDP}/json"):
        stop("chrome")
        if answers(f"{CDP}/json"):
            sys.exit(f"port {CDP_PORT} is already in use, set PLAY_CDP_PORT")
        spawn(
            "chrome",
            [chromium(), "--headless", f"--remote-debugging-port={CDP_PORT}"]
            + [f"--user-data-dir={RUN / 'profile'}", "--no-first-run"]
            + ["--window-size=1440,900", "about:blank"],
        )
        _wait(f"{CDP}/json", "chrome")
        started = True
    return started


def down() -> None:
    for name in ("opponent", "chrome", "api"):
        stop(name)
