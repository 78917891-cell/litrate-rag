"""把 tools/diagrams/*.html 渲染成 docs/images/*.png（Edge 无头 + CDP 全页截图）。

用法：python tools/render_diagrams.py [arch flow effect ...]
"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import websockets.sync.client as ws_client

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "tools" / "diagrams"
OUT = ROOT / "docs" / "images"
PORT = 9223
PROFILE = Path.home() / ".literag-diagram-profile"
W, SCALE = 1660, 1.5


class Page:
    def __init__(self, ws):
        self.ws = ws
        self._id = 0

    def send(self, method: str, **params):
        self._id += 1
        mid = self._id
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    def measure(self) -> tuple[int, int]:
        r = self.send(
            "Runtime.evaluate",
            expression="({w: Math.ceil(document.body.scrollWidth), h: Math.ceil(document.body.scrollHeight)})",
            returnByValue=True,
        )
        v = r["result"]["value"]
        return v["w"], v["h"]

    def shot(self, name: str, width: int, height: int):
        # 用实测 scrollWidth 裁剪，避免固定视口宽度在右侧留出空白
        # 必须显式给 clip：captureBeyondViewport 单独用时高度会退回视口高度，底部留一大片空白
        data = self.send(
            "Page.captureScreenshot",
            format="png",
            captureBeyondViewport=True,
            clip={"x": 0, "y": 0, "width": width, "height": height, "scale": 1},
        )
        raw = base64.b64decode(data["data"])
        path = OUT / f"{name}.png"
        path.write_bytes(raw)
        print(f"  saved {path.name} ({len(raw):,} B)")


def start_edge():
    subprocess.Popen(
        [
            EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars",
            "--no-first-run", "--no-default-browser-check", "--allow-file-access-from-files",
            f"--remote-debugging-port={PORT}", f"--user-data-dir={PROFILE}",
            f"--window-size={W},1000", "about:blank",
        ],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    for _ in range(40):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=1) as r:
                pages = [t for t in json.loads(r.read()) if t.get("type") == "page"]
            if pages:
                return pages[0]["webSocketDebuggerUrl"]
        except Exception:
            pass
        time.sleep(0.5)
    raise RuntimeError("CDP 未就绪")


def main(argv: list[str]) -> int:
    jobs = argv[1:] or [p.stem for p in sorted(SRC.glob("*.html"))]
    ws_url = start_edge()
    with ws_client.connect(ws_url, max_size=None) as ws:
        page = Page(ws)
        page.send("Page.enable")
        page.send("Runtime.enable")
        page.send("Emulation.setDeviceMetricsOverride", width=W, height=1000, deviceScaleFactor=SCALE, mobile=False)
        for name in jobs:
            # 走本地 http 而不是 file://：Edge 在无头模式下对 file:// 有额外限制，
            # 且 file:// 下部分字体/资源加载不稳定。先用 python -m http.server 8899 起静态服务。
            url = f"http://127.0.0.1:8899/{name}.html"
            print(f"[{name}] {url}")
            page.send("Page.navigate", url=url)
            time.sleep(1.4)
            w, h = page.measure()
            print(f"  content {w}x{h}")
            page.shot(name, w, h)
    print("done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
