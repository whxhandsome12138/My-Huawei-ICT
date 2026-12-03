# -*- coding: utf-8 -*-
"""列出 Nexent 左侧导航里所有可点项（文字 + 位置），用于确认路由入口。"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cdp_shot import Cdp, launch, wait_devtools  # noqa: E402

import requests  # noqa: E402
import websockets  # noqa: E402

JS = r"""
(function(){
  const out=[];
  const seen=new Set();
  const all=[...document.querySelectorAll('button,a,[role="button"],[role="menuitem"],div,span')];
  all.forEach(e=>{
    const t=(e.textContent||'').replace(/\s+/g,' ').trim();
    if(!t || t.length>24) return;
    if(e.children.length>2) return;
    const r=e.getBoundingClientRect();
    if(r.width<8 || r.height<8) return;
    if(r.x>420) return;              // 只看左侧栏
    const key=t+'|'+Math.round(r.x)+','+Math.round(r.y);
    if(seen.has(key)) return; seen.add(key);
    out.push(t+'  @'+Math.round(r.x)+','+Math.round(r.y)+' '+Math.round(r.width)+'x'+Math.round(r.height)+' <'+e.tagName+'>');
  });
  return out.join('\n');
})()
"""


async def run(url: str, out: str) -> None:
    proc = launch(9340, 1600, 1000, 1)
    try:
        wait_devtools(9340)
        req = urllib.request.Request("http://127.0.0.1:9340/json/new?about:blank", method="PUT")
        with urllib.request.urlopen(req, timeout=5) as r:
            target = json.loads(r.read().decode())
        async with websockets.connect(target["webSocketDebuggerUrl"], max_size=64 * 1024 * 1024) as ws:
            c = Cdp(ws)
            await c.send("Page.enable")
            await c.send("Network.enable")
            await c.send("Runtime.enable")
            s = requests.Session()
            s.trust_env = False
            s.post(
                "http://127.0.0.1:3300/api/user/signin",
                json={"email": os.environ.get("NEXENT_EMAIL", "evalbot.liaoyu@gmail.com"),
                          "password": os.environ.get("NEXENT_PASSWORD", "EvalBot2026!")},
                timeout=30,
            )
            for ck in s.cookies:
                await c.send(
                    "Network.setCookie",
                    {"name": ck.name, "value": ck.value, "domain": "127.0.0.1", "path": "/"},
                )
            await c.send("Page.navigate", {"url": url})
            await asyncio.sleep(10)
            res = await c.send("Runtime.evaluate", {"expression": JS, "returnByValue": True})
            text = res.get("result", {}).get("value", "")
            with open(out, "w", encoding="utf-8") as f:
                f.write(text)
            print("wrote", out, len(text))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    asyncio.run(run(sys.argv[1], sys.argv[2]))
