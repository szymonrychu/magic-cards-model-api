"""Drive the page over Chromium's debug port and read it back as a few lines of text."""

from __future__ import annotations

import base64
import json
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

import websocket

from .server import BASE, CDP, RUN

SHOTS = RUN / "shots"
_KEYS = {"F2": 113, "F6": 117, "Escape": 27, "Enter": 13}

_READERS = (Path(__file__).parent / "page.js").read_text()


class Page:
    def __init__(self) -> None:
        with urllib.request.urlopen(f"{CDP}/json") as response:
            target = next(t for t in json.load(response) if t["type"] == "page")
        self.socket = websocket.create_connection(
            target["webSocketDebuggerUrl"], suppress_origin=True, timeout=60
        )
        self.sent = 0
        saved = RUN / "size.json"
        self.size(*(json.loads(saved.read_text()) if saved.exists() else (1440, 900, False)))

    def command(self, method: str, **params: Any) -> dict[str, Any]:
        self.sent += 1
        self.socket.send(json.dumps({"id": self.sent, "method": method, "params": params}))
        while True:
            reply = json.loads(self.socket.recv())
            if reply.get("id") == self.sent:
                if "error" in reply:
                    raise RuntimeError(reply["error"])
                return reply["result"]

    def size(self, width: int, height: int, mobile: bool = False) -> None:
        """Set the viewport. Emulation ends with the connection, so it is saved for the next one."""
        saved = RUN / "size.json"
        was_mobile = saved.exists() and json.loads(saved.read_text())[2]
        self.command(
            "Emulation.setDeviceMetricsOverride",
            width=width,
            height=height,
            deviceScaleFactor=1,
            mobile=mobile,
        )
        self.command("Emulation.setTouchEmulationEnabled", enabled=mobile)
        saved.write_text(json.dumps([width, height, mobile]))
        if mobile or was_mobile:
            time.sleep(1.5)  # the pointer type flipped, so the page loads again (`ui/touch.js`)

    def js(self, expression: str) -> Any:
        reply = self.command(
            "Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True
        )
        if "exceptionDetails" in reply:
            raise RuntimeError(reply["exceptionDetails"].get("exception"))
        return reply["result"].get("value")

    def goto(self, path: str = "/") -> None:
        if not path.startswith("/"):
            sys.exit(f"goto takes a path on the local server, starting with /: {path}")
        self.command("Page.navigate", url=BASE + path)
        time.sleep(1.5)

    def state(self) -> dict[str, Any]:
        return self.js(f"{_READERS};__play.state()")

    def find(self, what: str, index: int = 0) -> dict[str, Any] | None:
        """A visible control or card by exact name, data-testid, card id, else part of a name."""
        return self.js(f"{_READERS};__play.find({json.dumps(what)},{index})")

    def click_css(self, selector: str) -> bool:
        """Click the first visible element matching `selector`, False when there is none."""
        found = self.js(f"{_READERS};__play.point({json.dumps(selector)})")
        if found:
            self.click_at(found["x"], found["y"])
        return bool(found)

    def visible(self, selector: str) -> bool:
        return self.js(f"{_READERS};__play.point({json.dumps(selector)})") is not None

    def click_at(self, x: float, y: float) -> None:
        for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
            moved = kind == "mouseMoved"
            self.command(
                "Input.dispatchMouseEvent",
                type=kind,
                x=x,
                y=y,
                button="none" if moved else "left",
                clickCount=0 if moved else 1,
            )
        # off the card again, so no hover preview covers the next target
        self.command("Input.dispatchMouseEvent", type="mouseMoved", x=2, y=2)

    def key(self, name: str) -> None:
        for kind in ("keyDown", "keyUp"):
            self.command(
                "Input.dispatchKeyEvent",
                type=kind,
                key=name,
                code=name,
                windowsVirtualKeyCode=_KEYS.get(name, 0),
            )

    def shot(self, name: str) -> Path:
        SHOTS.mkdir(parents=True, exist_ok=True)
        path = SHOTS / f"{name}.png"
        data = self.command("Page.captureScreenshot", format="png")["data"]
        path.write_bytes(base64.b64decode(data))
        return path

    def show(self, full: bool = False) -> None:
        """Print what changed since the last print (`full`: everything)."""
        now = {k: " | ".join(v) if isinstance(v, list) else v for k, v in self.state().items()}
        saved = RUN / "last.json"
        before = {} if full or not saved.exists() else json.loads(saved.read_text())
        for key, value in now.items():
            if before.get(key) != value:
                print(f"{key}: {value}")
        if gone := [key for key in before if key not in now]:
            print("gone:", ", ".join(gone))
        saved.write_text(json.dumps(now))

    def settle(self, limit: float = 40) -> None:
        """Wait until this seat is asked something: a decision, or priority with no run going."""
        start, calm = time.time(), 0
        while time.time() - start < limit and calm < 3:
            asked = self.js("document.body.dataset.waitingFor") in ("me", "decision", "over")
            calm = calm + 1 if asked and "Stop" not in self.state()["buttons"] else 0
            time.sleep(0.4)
        print(f"[settled {time.time() - start:.1f}s]" if calm == 3 else "[NOT settled]")
