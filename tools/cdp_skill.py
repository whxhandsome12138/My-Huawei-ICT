# -*- coding: utf-8 -*-
"""截 Nexent 智能体配置页里的技能详情弹窗。

技能卡片是 flex 布局里的 div，直接用坐标点不一定命中，所以：
1. 先滚到技能区；
2. 用 querySelectorAll 找文字等于技能名的**最内层**元素，再向上找可点击祖先；
3. 依次尝试 click() 与真实鼠标事件；
4. 点完 dump 正文，确认弹窗真的开了再截图。

用法：
    python tools\\cdp_skill.py --name assess-and-explain --out deliver\\A_assets\\shots\\11_skill_detail.png
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cdp_shot import Cdp, launch, wait_devtools  # noqa: E402

import requests  # noqa: E402
import websockets  # noqa: E402

BASE = "http://127.0.0.1:3300"
EMAIL = os.environ.get("NEXENT_EMAIL", "evalbot.liaoyu@gmail.com")
PASSWORD = os.environ.get("NEXENT_PASSWORD", "EvalBot2026!")

# 找到文字为 t 的元素，返回它和可点击祖先的坐标
FIND = r"""
(function(t){
  const els=[...document.querySelectorAll('div,span,p,button,a')];
  let hit=els.filter(e=>(e.textContent||'').trim()===t);
  if(!hit.length) return {err:'MISS'};
  hit.sort((a,b)=>a.getBoundingClientRect().width*a.getBoundingClientRect().height
                 -b.getBoundingClientRect().width*b.getBoundingClientRect().height);
  const e=hit[0];
  let n=e, target=e;
  for(let i=0;i<6 && n;i++){
    const r=n.getBoundingClientRect();
    if(r.width>60 && r.height>28){ target=n; break; }
    n=n.parentElement;
  }
  const r=target.getBoundingClientRect();
  return {x:Math.round(r.x+r.width/2), y:Math.round(r.y+r.height/2),
          w:Math.round(r.width), h:Math.round(r.height),
          tag:target.tagName, cls:(target.className||'').toString().slice(0,60)};
})
"""

SCROLL = r"""
(function(y){
  const all=[...document.querySelectorAll('div')].filter(e=>e.scrollHeight-e.clientHeight>200);
  all.sort((a,b)=>(b.scrollHeight-b.clientHeight)-(a.scrollHeight-a.clientHeight));
  if(!all.length) return 'none';
  const e=all[0]; e.scrollTop=y;
  return {top:e.scrollTop, max:e.scrollHeight-e.clientHeight};
})
"""


async def run(a) -> None:
    proc = launch(a.port, a.width, a.height, a.scale)
    try:
        wait_devtools(a.port)
        req = urllib.request.Request(
            f"http://127.0.0.1:{a.port}/json/new?about:blank", method="PUT")
        with urllib.request.urlopen(req, timeout=5) as r:
            tgt = json.loads(r.read().decode())
        async with websockets.connect(tgt["webSocketDebuggerUrl"],
                                      max_size=64 * 1024 * 1024) as ws:
            c = Cdp(ws)
            await c.send("Page.enable")
            await c.send("Network.enable")
            await c.send("Runtime.enable")
            await c.send("Emulation.setDeviceMetricsOverride",
                         {"width": a.width, "height": a.height,
                          "deviceScaleFactor": a.scale, "mobile": False})

            s = requests.Session()
            s.trust_env = False
            s.post(f"{BASE}/api/user/signin",
                   json={"email": EMAIL, "password": PASSWORD}, timeout=30)
            for ck in s.cookies:
                await c.send("Network.setCookie",
                             {"name": ck.name, "value": ck.value,
                              "domain": "127.0.0.1", "path": "/"})

            await c.send("Page.navigate", {"url": BASE + a.path})
            await asyncio.sleep(a.wait)

            res = await c.send("Runtime.evaluate",
                               {"expression": f"({SCROLL})({a.scroll})",
                                "returnByValue": True})
            print("scroll:", res.get("result", {}).get("value"))
            await asyncio.sleep(1.5)

            res = await c.send("Runtime.evaluate", {
                "expression": f"({FIND})({json.dumps(a.name, ensure_ascii=False)})",
                "returnByValue": True})
            if res.get("exceptionDetails"):
                print("JS error:", json.dumps(res["exceptionDetails"], ensure_ascii=False)[:400])
                return
            val = res.get("result", {}).get("value")
            print("target:", val)
            if not isinstance(val, dict) or "x" not in val:
                return

            for t in ("mousePressed", "mouseReleased"):
                await c.send("Input.dispatchMouseEvent", {
                    "type": t, "x": val["x"], "y": val["y"],
                    "button": "left", "clickCount": 1})
            await asyncio.sleep(a.click_wait)

            res = await c.send("Runtime.evaluate",
                               {"expression": "document.body.innerText", "returnByValue": True})
            txt = res.get("result", {}).get("value", "")
            print("textlen:", len(txt))
            if a.dump:
                os.makedirs(os.path.dirname(a.dump) or ".", exist_ok=True)
                with open(a.dump, "w", encoding="utf-8") as f:
                    f.write(txt)
                print("dumped", a.dump)

            shot = await c.send("Page.captureScreenshot",
                                {"format": "png", "captureBeyondViewport": False})
            os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
            with open(a.out, "wb") as f:
                f.write(base64.b64decode(shot["data"]))
            print("saved", a.out, os.path.getsize(a.out), "bytes")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except Exception:
            proc.kill()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--path", default="/zh/agents/3")
    ap.add_argument("--scroll", type=int, default=1050)
    ap.add_argument("--dump", default="")
    ap.add_argument("--wait", type=float, default=12.0)
    ap.add_argument("--click-wait", type=float, default=4.0)
    ap.add_argument("--width", type=int, default=1600)
    ap.add_argument("--height", type=int, default=1000)
    ap.add_argument("--scale", type=float, default=2.0)
    ap.add_argument("--port", type=int, default=9337)
    asyncio.run(run(ap.parse_args()))


if __name__ == "__main__":
    main()
