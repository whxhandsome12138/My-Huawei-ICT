# -*- coding: utf-8 -*-
"""用 Chrome DevTools Protocol 截网页图（含登录态注入）。

用法：
  python tools/cdp_shot.py --url http://127.0.0.1:3300/zh/agents --out a.png
  python tools/cdp_shot.py --url ... --out ... --login evalbot.liaoyu@gmail.com:PASS
  python tools/cdp_shot.py --url ... --out ... --click "text=智能体"   # 可选：先点一个元素

只依赖 requests + websockets，不需要 playwright。
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

os.environ["NO_PROXY"] = "*"
for _k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
    os.environ.pop(_k, None)

import requests  # noqa: E402
import websockets  # noqa: E402

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = os.path.join(tempfile.gettempdir(), "cdp_shot_profile")


def launch(port: int, width: int, height: int, scale: int) -> subprocess.Popen:
    os.makedirs(PROFILE, exist_ok=True)
    args = [
        CHROME,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={PROFILE}",
        "--headless=new",
        "--disable-gpu",
        "--hide-scrollbars",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=Translate,BackForwardCache",
        "--force-device-scale-factor=1",
        f"--window-size={width},{height}",
        "about:blank",
    ]
    return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait_devtools(port: int, timeout: float = 25.0) -> str:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=2) as r:
                info = json.loads(r.read().decode())
                return info["webSocketDebuggerUrl"]
        except Exception:
            time.sleep(0.3)
    raise RuntimeError("DevTools 没起来")


class Cdp:
    def __init__(self, ws):
        self.ws = ws
        self._id = 0

    async def send(self, method: str, params: dict | None = None, timeout: float = 60.0):
        self._id += 1
        mid = self._id
        await self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        t0 = time.time()
        while True:
            if time.time() - t0 > timeout:
                raise TimeoutError(method)
            raw = await asyncio.wait_for(self.ws.recv(), timeout=timeout)
            msg = json.loads(raw)
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})


async def shoot(args) -> None:
    proc = launch(args.port, args.width, args.height, args.scale)
    try:
        browser_ws = wait_devtools(args.port)
        # 新建标签页（新版 Chrome 要求 PUT）
        req = urllib.request.Request(
            f"http://127.0.0.1:{args.port}/json/new?about:blank", method="PUT"
        )
        with urllib.request.urlopen(req, timeout=5) as r:
            target = json.loads(r.read().decode())
        async with websockets.connect(target["webSocketDebuggerUrl"], max_size=64 * 1024 * 1024) as ws:
            c = Cdp(ws)
            await c.send("Page.enable")
            await c.send("Network.enable")
            await c.send("Runtime.enable")
            await c.send(
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": args.width,
                    "height": args.height,
                    "deviceScaleFactor": args.scale,
                    "mobile": False,
                },
            )

            if args.login:
                email, _, password = args.login.partition(":")
                s = requests.Session()
                s.trust_env = False
                r = s.post(
                    args.base + "/api/user/signin",
                    json={"email": email, "password": password},
                    timeout=30,
                )
                r.raise_for_status()
                for ck in s.cookies:
                    await c.send(
                        "Network.setCookie",
                        {
                            "name": ck.name,
                            "value": ck.value,
                            "domain": args.cookie_domain,
                            "path": "/",
                        },
                    )

            await c.send("Page.navigate", {"url": args.url})
            await asyncio.sleep(args.wait)

            # 任意 JS：用来在我们的 App 里填邀请码登录，比注入 Cookie 稳
            for snippet in ([args.js] if args.js else []):
                res = await c.send(
                    "Runtime.evaluate",
                    {"expression": snippet, "returnByValue": True, "awaitPromise": True},
                    timeout=args.js_timeout,
                )
                print("js:", res.get("result", {}).get("value"))
                await asyncio.sleep(args.click_wait)

            if args.click:
                js = (
                    "(() => {const els=[...document.querySelectorAll('*')];"
                    f"const t={json.dumps(args.click)};"
                    "const el=els.find(e=>e.children.length===0 && e.textContent.trim()===t);"
                    "if(el){el.click();return 'clicked';}return 'notfound';})()"
                )
                res = await c.send(
                    "Runtime.evaluate", {"expression": js, "returnByValue": True}
                )
                print("click:", res.get("result", {}).get("value"))
                await asyncio.sleep(args.click_wait)

            if args.scroll:
                await c.send(
                    "Runtime.evaluate",
                    {"expression": f"window.scrollTo(0,{args.scroll})", "returnByValue": True},
                )
                await asyncio.sleep(0.8)

            if args.full:
                metrics = await c.send("Page.getLayoutMetrics")
                css = metrics.get("cssContentSize") or metrics.get("contentSize")
                h = int(css["height"])
                await c.send(
                    "Emulation.setDeviceMetricsOverride",
                    {
                        "width": args.width,
                        "height": min(h, 8000),
                        "deviceScaleFactor": args.scale,
                        "mobile": False,
                    },
                )
                await asyncio.sleep(0.5)

            shot = await c.send(
                "Page.captureScreenshot", {"format": "png", "captureBeyondViewport": bool(args.full)}
            )
            data = base64.b64decode(shot["data"])
            os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
            with open(args.out, "wb") as f:
                f.write(data)
            print(f"saved {args.out} ({len(data)} bytes)")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except Exception:
            proc.kill()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--base", default="http://127.0.0.1:3300")
    ap.add_argument("--login", default="", help="email:password")
    ap.add_argument("--cookie-domain", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=9333)
    ap.add_argument("--width", type=int, default=1600)
    ap.add_argument("--height", type=int, default=1000)
    ap.add_argument("--scale", type=int, default=2)
    ap.add_argument("--wait", type=float, default=6.0)
    ap.add_argument("--click", default="")
    ap.add_argument("--click-wait", type=float, default=3.0)
    ap.add_argument("--js", default="", help="页面加载后执行的 JS（例如填表单登录）")
    ap.add_argument("--js-file", default="", help="同上，从 UTF-8 文件读，避免多行命令行转义")
    ap.add_argument("--js-timeout", type=float, default=60.0,
                    help="等 --js 里 await 完成的秒数；对话类 JS 要设大（如 300）")
    ap.add_argument("--scroll", type=int, default=0)
    ap.add_argument("--full", action="store_true")
    args = ap.parse_args()
    if args.js_file:
        with open(args.js_file, encoding="utf-8") as fh:
            args.js = fh.read()
    asyncio.run(shoot(args))


if __name__ == "__main__":
    main()
