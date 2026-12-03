# -*- coding: utf-8 -*-
"""跑真实问答（Nexent SSE）→ 打开该会话的前端页面 → 截图。

为什么绕这一圈：Nexent 对话输入框是受控组件，CDP insertText 打不进去；
但 `/api/agent/run` 能正常跑，跑完会话会出现在前端「最近对话」里，
用 `/zh/newchat?conversation_id=<id>` 打开就是**真实渲染**的记录。

用法：
    python tools\\qa_shot.py --query "评估 Es2-467acf3acb6a8191d6ef" ^
        --out deliver\\A_assets\\shots\\05_qa.png --json out.json
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

for _k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
    os.environ.pop(_k, None)
os.environ["NO_PROXY"] = "*"

import requests  # noqa: E402

BASE = "http://127.0.0.1:3300"
EMAIL = os.environ.get("NEXENT_EMAIL", "evalbot.liaoyu@gmail.com")
PASSWORD = os.environ.get("NEXENT_PASSWORD", "EvalBot2026!")
AGENT_ID = 3


def login() -> tuple[requests.Session, dict]:
    s = requests.Session()
    s.trust_env = False
    r = s.post(f"{BASE}/api/user/signin", json={"email": EMAIL, "password": PASSWORD}, timeout=30)
    r.raise_for_status()
    tok = s.cookies.get("nexent_access_token")
    if not tok:
        raise RuntimeError(r.text[:300])
    return s, {"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=utf-8"}


def latest_conversation(sess, headers) -> int | None:
    now = int(time.time() * 1000)
    r = sess.get(f"{BASE}/api/conversation/list",
                 params={"today_start_ms": now - 86400000, "week_start_ms": now - 7 * 86400000},
                 headers=headers, timeout=30)
    if r.status_code != 200:
        return None
    items = (r.json().get("data") or {}).get("items") or []
    items = [i for i in items if i.get("agent_id") == AGENT_ID]
    return items[0]["conversation_id"] if items else None


def run_turn(sess, headers, query, history, conv_id=None, timeout=300) -> dict:
    payload = {"query": query, "history": history, "agent_id": AGENT_ID}
    if conv_id:
        payload["conversation_id"] = conv_id
    r = sess.post(f"{BASE}/api/agent/run", json=payload, headers=headers, stream=True, timeout=(15, timeout))
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")

    buf_final: list[str] = []
    buf_content: list[str] = []
    tools: list[str] = []
    for raw in r.iter_lines(decode_unicode=False):
        if not raw:
            continue
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        try:
            o = json.loads(line[5:].strip())
        except Exception:  # noqa: BLE001
            continue
        t = o.get("type")
        c = o.get("content")
        if t == "tool" and o.get("tool_name"):
            if o["tool_name"] not in tools:
                tools.append(o["tool_name"])
        elif t == "final_answer" and isinstance(c, str):
            buf_final.append(c)
        elif t == "content" and isinstance(c, str):
            buf_content.append(c)

    return {"tools": tools, "answer": "".join(buf_final) or "".join(buf_content)}


async def shoot(a, conv_id: int) -> None:
    from cdp_shot import Cdp, launch, wait_devtools
    import websockets

    proc = launch(a.port, a.width, a.height, 1)
    try:
        wait_devtools(a.port)
        req = urllib.request.Request(f"http://127.0.0.1:{a.port}/json/new?about:blank", method="PUT")
        with urllib.request.urlopen(req, timeout=5) as r:
            target = json.loads(r.read().decode())
        async with websockets.connect(target["webSocketDebuggerUrl"], max_size=64 * 1024 * 1024) as ws:
            c = Cdp(ws)
            for m in ("Page.enable", "Network.enable", "Runtime.enable"):
                await c.send(m)
            await c.send("Emulation.setDeviceMetricsOverride",
                         {"width": a.width, "height": a.height,
                          "deviceScaleFactor": a.scale, "mobile": False})

            s, _ = login()
            for ck in s.cookies:
                await c.send("Network.setCookie",
                             {"name": ck.name, "value": ck.value, "domain": "127.0.0.1", "path": "/"})

            await c.send("Page.navigate", {"url": f"{BASE}/zh/newchat?conversation_id={conv_id}"})
            await asyncio.sleep(a.wait)

            if a.scroll:
                await c.send("Runtime.evaluate",
                             {"expression": f"window.scrollBy(0,{int(a.scroll)})", "returnByValue": True})
                await asyncio.sleep(1.2)

            shot = await c.send("Page.captureScreenshot",
                                {"format": "png", "captureBeyondViewport": False})
            os.makedirs(os.path.dirname(a.out), exist_ok=True)
            with open(a.out, "wb") as f:
                f.write(base64.b64decode(shot["data"]))
            print("saved", a.out, os.path.getsize(a.out), "bytes")

            if a.dump:
                res = await c.send("Runtime.evaluate",
                                   {"expression": "document.body.innerText", "returnByValue": True})
                with open(a.dump, "w", encoding="utf-8") as f:
                    f.write(res.get("result", {}).get("value", ""))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except Exception:
            proc.kill()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--query", action="append", default=[])
    ap.add_argument("--out", required=True)
    ap.add_argument("--wait", type=float, default=14.0)
    ap.add_argument("--width", type=int, default=1600)
    ap.add_argument("--height", type=int, default=1000)
    ap.add_argument("--scale", type=float, default=2.0)
    ap.add_argument("--port", type=int, default=9360)
    ap.add_argument("--scroll", type=int, default=0)
    ap.add_argument("--dump", default="")
    ap.add_argument("--json", default="")
    ap.add_argument("--conv", type=int, default=0, help="复用已有会话，不跑新问答")
    a = ap.parse_args()

    sess, headers = login()
    turns = []
    conv = a.conv or None
    if not a.conv:
        history: list[dict] = []
        for q in a.query:
            t0 = time.time()
            r = run_turn(sess, headers, q, history, conv)
            turns.append({"query": q, "tools": r["tools"], "answer": r["answer"],
                          "elapsed_s": round(time.time() - t0, 1)})
            print(f"[turn] {q[:26]} -> tools={r['tools']} chars={len(r['answer'])}")
            history = history + [{"role": "user", "content": q},
                                 {"role": "assistant", "content": r["answer"]}]
        conv = latest_conversation(sess, headers)
        print("conversation_id =", conv)

    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"conversation_id": conv, "turns": turns}, f, ensure_ascii=False, indent=2)

    asyncio.run(shoot(a, conv))


if __name__ == "__main__":
    main()
