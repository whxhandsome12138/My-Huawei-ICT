# -*- coding: utf-8 -*-
"""CDP 流程截图：导航 → 点文字 → 输入 → 回车 → 截图。

比 cdp_click.py 多两件事：
1. 能把文字打进输入框（React 受控组件必须用 CDP 的 Input.insertText，直接改 value 不触发 onChange）；
2. 点完/打完能直接出图，不用再跑一次 cdp_shot.py。

用法：
    python tools\\cdp_flow.py --url http://127.0.0.1:3300/zh/agents/3 ^
        --click "智能体调试" --click-wait 6 ^
        --type "评估 Es2-467acf3acb6a8191d6ef" --enter --reply-wait 45 ^
        --out deliver\\A_assets\\shots\\05_qa.png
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

# 找可见输入框：优先 contenteditable，其次 textarea / input[type=text]
FIND_INPUT = r"""
(function(){
  const cands=[...document.querySelectorAll('[contenteditable="true"],textarea,input[type="text"]')]
    .filter(e=>{const r=e.getBoundingClientRect();return r.width>200 && r.height>16 && r.bottom<window.innerHeight;});
  if(!cands.length) return null;
  const e=cands[cands.length-1];
  const r=e.getBoundingClientRect();
  return {x:Math.round(r.x+r.width/2), y:Math.round(r.y+r.height/2), tag:e.tagName};
})()
"""

CLICK_BY_TEXT = r"""
(function(t){
  const all=[...document.querySelectorAll('button,a,[role="button"],[role="tab"],div,span,li')];
  // 先精确匹配叶子节点，再退化到包含匹配（取面积最小的那个，避免点到外层容器）
  let hit=all.filter(e=>(e.textContent||'').trim()===t && e.children.length<=2);
  if(!hit.length) hit=all.filter(e=>(e.textContent||'').trim().includes(t) && e.children.length<=2);
  if(!hit.length) return 'MISS';
  hit.sort((a,b)=>{const ra=a.getBoundingClientRect(),rb=b.getBoundingClientRect();
    return ra.width*ra.height-rb.width*rb.height;});
  const e=hit[0]; const r=e.getBoundingClientRect();
  if(r.width<2||r.height<2) return 'INVISIBLE';
  return {x:Math.round(r.x+r.width/2), y:Math.round(r.y+r.height/2), text:(e.textContent||'').trim().slice(0,20)};
})
"""


async def run(a) -> None:
    proc = launch(a.port, a.width, a.height, a.scale)
    try:
        wait_devtools(a.port)
        req = urllib.request.Request(f"http://127.0.0.1:{a.port}/json/new?about:blank", method="PUT")
        with urllib.request.urlopen(req, timeout=5) as r:
            target = json.loads(r.read().decode())
        async with websockets.connect(target["webSocketDebuggerUrl"], max_size=64 * 1024 * 1024) as ws:
            c = Cdp(ws)
            await c.send("Page.enable")
            await c.send("Network.enable")
            await c.send("Runtime.enable")
            await c.send("Emulation.setDeviceMetricsOverride",
                         {"width": a.width, "height": a.height,
                          "deviceScaleFactor": a.scale, "mobile": False})

            s = requests.Session()
            s.trust_env = False
            s.post(f"{BASE}/api/user/signin", json={"email": EMAIL, "password": PASSWORD}, timeout=30)
            for ck in s.cookies:
                await c.send("Network.setCookie",
                             {"name": ck.name, "value": ck.value, "domain": "127.0.0.1", "path": "/"})

            await c.send("Page.navigate", {"url": a.url})
            await asyncio.sleep(a.wait)

            for text in a.click or []:
                # 用参数化写法，避免中文被转义坏掉
                res = await c.send("Runtime.evaluate", {
                    "expression": f"({CLICK_BY_TEXT})({json.dumps(text, ensure_ascii=False)})",
                    "returnByValue": True})
                val = res.get("result", {}).get("value")
                print(f"click {text!r} -> {val}")
                if isinstance(val, dict) and "x" in val:
                    for t in ("mousePressed", "mouseReleased"):
                        await c.send("Input.dispatchMouseEvent", {
                            "type": t, "x": val["x"], "y": val["y"],
                            "button": "left", "clickCount": 1})
                await asyncio.sleep(a.click_wait)

            if a.type:
                res = await c.send("Runtime.evaluate", {"expression": FIND_INPUT, "returnByValue": True})
                box = res.get("result", {}).get("value")
                print("input box:", box)
                if box:
                    await c.send("Input.dispatchMouseEvent", {
                        "type": "mousePressed", "x": box["x"], "y": box["y"],
                        "button": "left", "clickCount": 1})
                    await c.send("Input.dispatchMouseEvent", {
                        "type": "mouseReleased", "x": box["x"], "y": box["y"],
                        "button": "left", "clickCount": 1})
                    await asyncio.sleep(0.6)
                    await c.send("Input.insertText", {"text": a.type})
                    await asyncio.sleep(0.8)
                    if a.enter:
                        for t in ("keyDown", "char", "keyUp"):
                            await c.send("Input.dispatchKeyEvent", {
                                "type": t, "key": "Enter", "code": "Enter",
                                "windowsVirtualKeyCode": 13, "nativeVirtualKeyCode": 13,
                                "text": "\r" if t == "char" else ""})
                        print("sent Enter")
                    await asyncio.sleep(a.reply_wait)

            if a.scroll:
                await c.send("Runtime.evaluate", {
                    "expression": f"window.scrollBy(0,{int(a.scroll)})", "returnByValue": True})
                await asyncio.sleep(1.0)

            if a.dump:
                res = await c.send("Runtime.evaluate", {
                    "expression": "document.body.innerText", "returnByValue": True})
                txt = res.get("result", {}).get("value", "")
                with open(a.dump, "w", encoding="utf-8") as f:
                    f.write(txt)
                print("dumped", a.dump, len(txt))

            shot = await c.send("Page.captureScreenshot",
                                {"format": "png", "captureBeyondViewport": False})
            os.makedirs(os.path.dirname(a.out), exist_ok=True)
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
    ap.add_argument("--url", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--click", action="append", default=[])
    ap.add_argument("--click-wait", type=float, default=4.0)
    ap.add_argument("--type", default="")
    ap.add_argument("--enter", action="store_true")
    ap.add_argument("--reply-wait", type=float, default=45.0)
    ap.add_argument("--scroll", type=int, default=0)
    ap.add_argument("--dump", default="")
    ap.add_argument("--wait", type=float, default=8.0)
    ap.add_argument("--width", type=int, default=1600)
    ap.add_argument("--height", type=int, default=1000)
    ap.add_argument("--scale", type=float, default=2.0)
    ap.add_argument("--port", type=int, default=9350)
    asyncio.run(run(ap.parse_args()))


if __name__ == "__main__":
    main()
