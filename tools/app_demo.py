# -*- coding: utf-8 -*-
"""在真机尺寸下跑一次完整评估，然后把过程和回答截下来。

用法：
  python repo/tools/app_demo.py --out shots/app_评估.png [--code LYF-XXXX-XXXX]
  python repo/tools/app_demo.py --url http://127.0.0.1:9740/ --subject sub-C03 \
      --query "Es2-467acf3acb6a8191d6ef 这次偏离在哪？" --timeout 180

它做的事：无头 Chrome 打开 App → 填受试者编号与问题 → 点「开始评估」→
轮询 #answer 直到出现正文（或超时）→ 全页截图，并把工具轨迹打到 stdout。
和 cdp_shot.py 的区别：那个只截图，这个会「用一次」。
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

import websockets  # noqa: E402

DEFAULT_QUERY = "Es2-467acf3acb6a8191d6ef 这次偏离在哪？参照分布多少人？"


async def run(args) -> int:
    proc = launch(args.port, args.width, args.height, args.scale)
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
            await c.send("Page.navigate", {"url": args.url})
            await asyncio.sleep(3)

            if args.code:
                typed = """
                (() => {
                  const g = document.querySelector('#gate');
                  if (!g || g.hidden) return 'already-in';
                  const box = document.querySelector('#code');
                  box.value = %s;
                  box.dispatchEvent(new Event('input', {bubbles:true}));
                  document.querySelector('#login').click();
                  return 'logging-in';
                })()
                """ % json.dumps(args.code)
                r = await c.send("Runtime.evaluate", {"expression": typed, "returnByValue": True})
                print("login:", r.get("result", {}).get("value"))
                await asyncio.sleep(2.5)
                probe_me = "document.querySelector('#gate').hidden ? 'in' : 'still-out'"
                r = await c.send("Runtime.evaluate", {"expression": probe_me, "returnByValue": True})
                state = r.get("result", {}).get("value")
                print("gate:", state)
                if state != "in":
                    print("登录没成功（码不对或服务没起），截图后退出")
                    shot = await c.send(
                        "Page.captureScreenshot", {"format": "png", "captureBeyondViewport": True}
                    )
                    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
                    with open(args.out, "wb") as fh:
                        fh.write(base64.b64decode(shot["data"]))
                    print("saved", args.out)
                    return 4

            fill = """
            (() => {
              const s = document.querySelector('#subject');
              if (s) { s.value = %s; s.dispatchEvent(new Event('input', {bubbles:true})); }
              const q = document.querySelector('#query');
              if (q) { q.value = %s; q.dispatchEvent(new Event('input', {bubbles:true})); }
              const b = document.querySelector('#send');
              if (!b) return 'no-send';
              b.click();
              return 'sent';
            })()
            """ % (json.dumps(args.subject), json.dumps(args.query))
            res = await c.send("Runtime.evaluate", {"expression": fill, "returnByValue": True})
            status = res.get("result", {}).get("value")
            print("send:", status)
            if status != "sent":
                return 2

            deadline = asyncio.get_event_loop().time() + args.timeout
            answer = ""
            tools = ""
            while asyncio.get_event_loop().time() < deadline:
                await asyncio.sleep(3)
                probe = """
                (() => {
                  const a = document.querySelector('#answer');
                  const t = document.querySelector('#tools');
                  const s = document.querySelector('#send');
                  return {answer: a ? a.innerText.trim() : '',
                          tools: t ? t.innerText.trim() : '',
                          busy: s ? s.disabled : false};
                })()
                """
                r = await c.send("Runtime.evaluate", {"expression": probe, "returnByValue": True})
                v = r.get("result", {}).get("value") or {}
                answer, tools = v.get("answer", ""), v.get("tools", "")
                # 结束信号是「发送」按钮恢复可点（app.js 在 done/error 后都会恢复），
                # 光看正文会出现「思考中…」这种非空假完成。
                if not v.get("busy") and len(answer) > 60:
                    break

            print("tools:", tools.replace("\n", " | ")[:300])
            print("answer_chars:", len(answer))
            print("answer_head:", answer[:200].replace("\n", " "))

            shot = await c.send(
                "Page.captureScreenshot", {"format": "png", "captureBeyondViewport": True}
            )
            os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
            with open(args.out, "wb") as fh:
                fh.write(base64.b64decode(shot["data"]))
            print("saved", args.out, os.path.getsize(args.out), "bytes")
            return 0 if answer else 3
    finally:
        proc.terminate()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:9740/")
    ap.add_argument("--out", default="app_shot.png")
    ap.add_argument("--subject", default="sub-C03")
    ap.add_argument("--code", default="", help="邀请码；给了就先登录")
    ap.add_argument("--query", default=DEFAULT_QUERY)
    ap.add_argument("--port", type=int, default=9301)
    ap.add_argument("--width", type=int, default=390)
    ap.add_argument("--height", type=int, default=844)
    ap.add_argument("--scale", type=int, default=2)
    ap.add_argument("--timeout", type=float, default=180.0)
    args = ap.parse_args()
    os.environ["NO_PROXY"] = "*"
    sys.exit(asyncio.run(run(args)))


if __name__ == "__main__":
    main()