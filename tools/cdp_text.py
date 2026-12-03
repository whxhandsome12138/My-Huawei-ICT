# -*- coding: utf-8 -*-
"""用 CDP 抓网页的可见文字（用于在看不到图的情况下核对截图内容对不对）。"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cdp_shot import Cdp, launch, wait_devtools  # noqa: E402

import requests  # noqa: E402
import websockets  # noqa: E402
import urllib.request  # noqa: E402

JS_DUMP = r"""
(() => {
  const out = [];
  const push = (t) => { t = (t||'').replace(/\s+/g,' ').trim(); if (t && t.length>0) out.push(t); };
  push('URL: ' + location.href);
  push('TITLE: ' + document.title);
  document.querySelectorAll('h1,h2,h3,h4,button,a,label,th,td,li,p,span,div').forEach(e => {
    if (e.children.length > 2) return;
    const st = getComputedStyle(e);
    if (st.display === 'none' || st.visibility === 'hidden') return;
    const r = e.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) return;
    push(e.innerText || e.textContent);
  });
  const uniq = [...new Set(out)];
  return uniq.slice(0, 400).join('\n');
})()
"""


async def dump(args) -> None:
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
            res = await c.send("Runtime.evaluate", {"expression": JS_DUMP, "returnByValue": True})
            text = res.get("result", {}).get("value", "")
            hrefs = await c.send(
                "Runtime.evaluate",
                {
                    "expression": "JSON.stringify([...new Set([...document.querySelectorAll('a[href]')].map(a=>a.getAttribute('href')))])",
                    "returnByValue": True,
                },
            )
            text += "\n\n=== HREFS ===\n" + str(hrefs.get("result", {}).get("value", ""))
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
    ap.add_argument("--base", default="http://127.0.0.1:3300")
    ap.add_argument("--login", default="")
    ap.add_argument("--cookie-domain", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=9334)
    ap.add_argument("--width", type=int, default=1600)
    ap.add_argument("--height", type=int, default=1000)
    ap.add_argument("--wait", type=float, default=8.0)
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    asyncio.run(dump(args))


if __name__ == "__main__":
    main()
