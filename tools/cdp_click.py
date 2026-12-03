# -*- coding: utf-8 -*-
"""点一下页面上的某个文字，然后把跳转后的 URL 与可见文字 dump 出来。"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cdp_shot import Cdp, launch, wait_devtools  # noqa: E402

import requests  # noqa: E402
import websockets  # noqa: E402

JS_CLICK = r"""
(() => {
  const t = %s;
  const els = [...document.querySelectorAll('*')];
  // 精确匹配叶子节点，否则匹配包含该文字的最近元素
  let el = els.find(e => e.children.length === 0 && (e.textContent||'').trim() === t);
  if (!el) el = els.find(e => (e.textContent||'').trim() === t);
  if (!el) el = els.find(e => (e.textContent||'').includes(t) && e.children.length <= 3);
  if (!el) return 'notfound';
  el.scrollIntoView({block:'center'});
  el.click();
  return 'clicked:' + (el.tagName||'') + ':' + (el.className||'').toString().slice(0,60);
})()
"""

JS_INFO = r"""
(() => {
  const out = [];
  out.push('URL: ' + location.href);
  out.push('TITLE: ' + document.title);
  const body = document.body.innerText || '';
  out.push('TEXTLEN: ' + body.length);
  out.push('---TEXT---');
  out.push(body.slice(0, 6000));
  return out.join('\n');
})()
"""


async def run(args) -> None:
    proc = launch(args.port, args.width, args.height, 1)
    try:
        wait_devtools(args.port)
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
                {"width": args.width, "height": args.height, "deviceScaleFactor": 1, "mobile": False},
            )
            if args.login:
                email, _, password = args.login.partition(":")
                s = requests.Session()
                s.trust_env = False
                rr = s.post(args.base + "/api/user/signin", json={"email": email, "password": password}, timeout=30)
                rr.raise_for_status()
                for ck in s.cookies:
                    await c.send(
                        "Network.setCookie",
                        {"name": ck.name, "value": ck.value, "domain": args.cookie_domain, "path": "/"},
                    )
            await c.send("Page.navigate", {"url": args.url})
            await asyncio.sleep(args.wait)
            for t in args.clicks:
                res = await c.send(
                    "Runtime.evaluate",
                    {"expression": JS_CLICK % json.dumps(t), "returnByValue": True},
                )
                print("CLICK", t, "->", res.get("result", {}).get("value"))
                await asyncio.sleep(args.click_wait)
            res = await c.send("Runtime.evaluate", {"expression": JS_INFO, "returnByValue": True})
            text = res.get("result", {}).get("value", "")
            if args.out:
                with open(args.out, "w", encoding="utf-8") as f:
                    f.write(text)
                print("wrote", args.out, len(text))
            else:
                print(text)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except Exception:
            proc.kill()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--base", default="http://127.0.0.1:3300")
    ap.add_argument("--login", default="")
    ap.add_argument("--cookie-domain", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=9335)
    ap.add_argument("--width", type=int, default=1600)
    ap.add_argument("--height", type=int, default=1000)
    ap.add_argument("--wait", type=float, default=8.0)
    ap.add_argument("--clicks", nargs="*", default=[])
    ap.add_argument("--click-wait", type=float, default=4.0)
    args = ap.parse_args()
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
