"""用 Edge 无头 + CDP 驱动截取 Literag 真实界面，产出 docs/images/*.png。

为什么不用 Playwright：本机没装（网络受限），但 Windows 自带 Edge 支持
--remote-debugging-port，裸 CDP 足以完成「导航 → 注入 JS 交互 → 截图」。

用法（需先起后端 8000 + 前端 3000）：
    python tools/capture_screens.py            # 全部页面
    python tools/capture_screens.py chat eval  # 只截指定页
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
OUT = ROOT / "docs" / "images"
PORT = 9222
PROFILE = Path.home() / ".literag-edge-profile"
W, H, SCALE = 1700, 1100, 1.6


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
                    raise RuntimeError(f"{method} failed: {msg['error']}")
                return msg.get("result", {})

    def goto(self, url: str, settle: float = 2.0):
        self.send("Page.navigate", url=url)
        time.sleep(settle)

    def js(self, expr: str, settle: float = 0.2):
        r = self.send(
            "Runtime.evaluate",
            expression=expr,
            returnByValue=True,
            awaitPromise=True,
        )
        time.sleep(settle)
        return r.get("result", {}).get("value")

    def wait_for(self, expr: str, timeout: float = 25.0, interval: float = 0.4) -> bool:
        """轮询 JS 条件为真。前端是客户端渲染 + SSE，只能靠轮询定稿。"""
        end = time.time() + timeout
        while time.time() < end:
            try:
                if self.js(expr, 0) is True:
                    return True
            except Exception:
                pass
            time.sleep(interval)
        return False

    def shot(self, name: str):
        OUT.mkdir(parents=True, exist_ok=True)
        data = self.send("Page.captureScreenshot", format="png", captureBeyondViewport=True)
        raw = base64.b64decode(data["data"])
        path = OUT / f"{name}.png"
        path.write_bytes(raw)
        print(f"  saved {path.name} ({len(raw):,} B)")


def click_by_text(text: str) -> str:
    """点击第一个文本完全匹配的可点元素。返回执行结果，便于失败时定位。"""
    return f"""(() => {{
      const nodes = [...document.querySelectorAll('button, a, [role=tab], label, span')];
      const hit = nodes.find(n => (n.innerText || '').trim() === {json.dumps(text)});
      if (!hit) return 'NOT_FOUND';
      (hit.closest('button, a, [role=tab], label') || hit).click();
      return 'CLICKED';
    }})()"""


def type_and_submit(text: str) -> str:
    """React 受控 textarea：必须用原生 setter + input 事件才会更新 state。"""
    return f"""(() => {{
      const ta = document.querySelector('textarea');
      if (!ta) return 'NO_TEXTAREA';
      const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
      setter.call(ta, {json.dumps(text)});
      ta.dispatchEvent(new Event('input', {{bubbles: true}}));
      const form = ta.closest('form');
      if (form) {{ form.requestSubmit(); return 'SUBMITTED'; }}
      return 'NO_FORM';
    }})()"""


def _start_edge():
    subprocess.Popen(
        [
            EDGE,
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--no-first-run",
            "--no-default-browser-check",
            f"--remote-debugging-port={PORT}",
            f"--user-data-dir={PROFILE}",
            f"--window-size={W},{H}",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(40):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=1) as r:
                targets = json.loads(r.read())
            pages = [t for t in targets if t.get("type") == "page"]
            if pages:
                return pages[0]["webSocketDebuggerUrl"]
        except Exception:
            pass
        time.sleep(0.5)
    raise RuntimeError("Edge CDP 端口未就绪")


def main(argv: list[str]) -> int:
    want = set(argv[1:])
    ws_url = _start_edge()
    with ws_client.connect(ws_url, max_size=None) as ws:
        page = Page(ws)
        page.send("Page.enable")
        page.send("Runtime.enable")
        page.send(
            "Emulation.setDeviceMetricsOverride",
            width=W,
            height=H,
            deviceScaleFactor=SCALE,
            mobile=False,
        )

        def want_it(key: str) -> bool:
            return not want or key in want

        if want_it("paper"):
            print("[paper] 论文预览（切到「页面图片」标签，避开 headless 不能渲染 PDF 的限制）")
            page.goto("http://127.0.0.1:3000/papers/48f9d231873d", settle=3.0)
            page.js(click_by_text("页面图片"), settle=0.6)
            page.wait_for("document.querySelectorAll('img').length > 3", timeout=10)
            page.shot("02_paper_layout")

        if want_it("chat"):
            print("[chat] 精读对话（真实提问 → 等 SSE 完成 → 截答案与证据面板）")
            page.goto("http://127.0.0.1:3000/chat", settle=3.0)
            page.shot("03_chat_empty")
            print("  submit:", page.js(type_and_submit("Figure 3 说明了什么结论？"), settle=1.0))
            done = page.wait_for(
                "document.body.innerText.includes('[E1]') || "
                "document.body.innerText.includes('证据不足') || "
                "document.body.innerText.includes('未提及')",
                timeout=40,
            )
            print("  答案出现:", done)
            time.sleep(2.0)
            page.shot("04_chat_answer")

        if want_it("compare"):
            print("[compare] 横向对比（勾选全部论文 → 生成 → 截对比表）")
            page.goto("http://127.0.0.1:3000/compare", settle=3.0)
            page.shot("05_compare_empty")
            picked = page.js(
                """(() => {
                  const boxes = [...document.querySelectorAll('input[type=checkbox]')]
                    .filter(b => !b.disabled);
                  boxes.slice(0, 3).forEach(b => { if (!b.checked) b.click(); });
                  return boxes.length;
                })()""",
                settle=1.2,
            )
            print("  勾选复选框数:", picked)
            clicked = page.js(
                """(() => {
                  const btn = [...document.querySelectorAll('button')]
                    .find(b => (b.innerText || '').includes('生成对比'));
                  if (!btn) return 'NO_BUTTON';
                  if (btn.disabled) return 'DISABLED';
                  btn.click();
                  return 'CLICKED';
                })()""",
                settle=1.0,
            )
            print("  生成按钮:", clicked)
            ok = page.wait_for("document.querySelectorAll('table tr').length > 3", timeout=60)
            print("  对比表出现:", ok)
            time.sleep(2.0)
            page.shot("05_compare_table")

        for key, path, name, cond in [
            ("eval", "/eval", "06_eval", "document.querySelectorAll('table tr').length > 3"),
            ("prompts", "/prompts", "07_prompts", "document.body.innerText.includes('v1.')"),
            ("devlog", "/devlog", "08_devlog", "document.body.innerText.length > 800"),
            ("feedback", "/feedback", "09_feedback", "document.body.innerText.length > 500"),
            ("home", "/", "01_home", "document.body.innerText.includes('Literag')"),
        ]:
            if not want_it(key):
                continue
            print(f"[{key}] {path}")
            page.goto(f"http://127.0.0.1:3000{path}", settle=3.0)
            page.wait_for(cond, timeout=15)
            time.sleep(1.2)
            page.shot(name)

    print("done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
