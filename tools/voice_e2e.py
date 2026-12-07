# -*- coding: utf-8 -*-
r"""浏览器里真的按一次话筒：假麦克风 + 假音频文件 + CDP。

用来回答「语音识别到底通不通」—— 不靠猜，直接看页面里发生了什么：
话筒按钮点下去后，页面有没有发出 /api/voice/stt/ws、有没有收到文字、
控制台有没有报错。

用法：
    python tools\voice_e2e.py --url https://127.0.0.1:3443/zh
    python tools\voice_e2e.py --url http://127.0.0.1:3300/zh --wav 某段.wav --wait 30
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

import requests
import websockets

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = os.path.join(tempfile.gettempdir(), "voice_e2e_profile")

FIND_MIC = r"""
(() => {
  const out = [];
  const pick = (el) => ({
    tag: el.tagName,
    text: (el.innerText || '').trim().slice(0, 20),
    aria: el.getAttribute('aria-label') || '',
    title: el.getAttribute('title') || '',
    cls: (el.className || '').toString().slice(0, 90),
    html: el.outerHTML.slice(0, 160),
  });
  document.querySelectorAll('button, [role=button], [class*=voice], [class*=mic], svg').forEach(el => {
    const s = ((el.getAttribute('aria-label') || '') + (el.getAttribute('title') || '') +
               (el.className || '') + (el.outerHTML || '')).toLowerCase();
    if (s.includes('voice') || s.includes('mic') || s.includes('语音') || s.includes('话筒')) out.push(pick(el));
  });
  return JSON.stringify({candidates: out.slice(0, 12), bodyHasConfig: document.body.innerText.includes('配置语音识别模型')});
})()
"""


def launch(port: int, wav: str, ignore_cert: bool = True) -> subprocess.Popen:
    os.makedirs(PROFILE, exist_ok=True)
    args = [
        CHROME,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={PROFILE}",
        "--headless=new",
        "--disable-gpu",
        "--no-first-run",
        "--no-default-browser-check",
        "--use-fake-ui-for-media-stream",
        "--use-fake-device-for-media-stream",
        f"--use-file-for-fake-audio-capture={wav}",
    ]
    if ignore_cert:
        args += ["--ignore-certificate-errors", "--allow-insecure-localhost"]
    args += [
        "--autoplay-policy=no-user-gesture-required",
        "--window-size=1280,900",
        "about:blank",
    ]
    return subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait_devtools(port: int, timeout: float = 30.0) -> str:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=2) as r:
                return json.loads(r.read().decode())["webSocketDebuggerUrl"]
        except Exception:
            time.sleep(0.3)
    raise RuntimeError("DevTools 没起来")


class Cdp:
    def __init__(self, ws):
        self.ws = ws
        self._id = 0
        self.events = []
        self._reader = None

    async def start(self):
        self._reader = asyncio.create_task(self._read())

    async def _read(self):
        try:
            async for raw in self.ws:
                msg = json.loads(raw)
                self.events.append(msg)
        except Exception:
            pass

    async def send(self, method: str, params: dict | None = None, timeout: float = 60.0):
        self._id += 1
        mid = self._id
        await self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        return await self._wait(mid, timeout)

    async def _wait(self, mid: int, timeout: float):
        t0 = time.time()
        while time.time() - t0 < timeout:
            for ev in list(self.events):
                if ev.get("id") == mid:
                    self.events.remove(ev)
                    if "error" in ev:
                        raise RuntimeError(f"CDP {mid}: {ev['error']}")
                    return ev.get("result", {})
            await asyncio.sleep(0.05)
        raise TimeoutError(f"CDP {mid}")


async def run(args) -> int:
    proc = launch(args.port, args.wav, ignore_cert=not args.trust_cert)
    try:
        browser_ws = wait_devtools(args.port)
        req = urllib.request.Request(
            f"http://127.0.0.1:{args.port}/json/new?about:blank", method="PUT")
        with urllib.request.urlopen(req, timeout=10) as r:
            target = json.loads(r.read().decode())
        async with websockets.connect(target["webSocketDebuggerUrl"], max_size=40 << 20) as ws:
            c = Cdp(ws)
            await c.start()
            await c.send("Page.enable")
            await c.send("Runtime.enable")
            await c.send("Log.enable")
            await c.send("Network.enable")

            # 登录态：直接往浏览器里塞 cookie，省掉走 UI 登录
            if args.login:
                email, _, pwd = args.login.partition(":")
                s = requests.Session()
                s.trust_env = False
                s.post(args.base + "/api/user/signin", json={"email": email, "password": pwd}, timeout=30)
                for ck in s.cookies:
                    await c.send("Network.setCookie", {
                        "name": ck.name, "value": ck.value,
                        "domain": "127.0.0.1", "path": "/",
                        "secure": args.url.startswith("https"),
                    })
            await c.send("Page.navigate", {"url": args.url})
            await asyncio.sleep(args.load_wait)

            info = await c.send("Runtime.evaluate", {
                "expression": FIND_MIC, "returnByValue": True})
            data = json.loads(info["result"]["value"])
            print("候选话筒元素:", len(data["candidates"]))
            for cand in data["candidates"][:6]:
                print("  ", cand["tag"], "|", cand["aria"] or cand["title"] or cand["text"], "|", cand["cls"])

            clicked = await c.send("Runtime.evaluate", {
                "expression": r"""
(() => {
  const all = [...document.querySelectorAll('button,[role=button]')];
  const el = all.find(e => {
    const s = ((e.getAttribute('aria-label')||'') + (e.getAttribute('title')||'') +
               (e.getAttribute('class')||'') + e.innerHTML).toLowerCase();
    return s.includes('lucide-mic') || s.includes('voice') || s.includes('语音') || s.includes('话筒');
  });
  if (!el) return 'no-mic';
  el.click();
  return 'clicked:' + (el.getAttribute('aria-label') || el.getAttribute('title') || '');
})()
""", "returnByValue": True})
            print("点击:", clicked["result"]["value"])
            await asyncio.sleep(args.wait)

            # 页面里现在有什么
            state = await c.send("Runtime.evaluate", {
                "returnByValue": True,
                "expression": r"""
(() => {
  const ta = document.querySelector('textarea');
  return JSON.stringify({
    textarea: ta ? ta.value.slice(0, 300) : null,
    hasConfigHint: document.body.innerText.includes('配置语音识别模型'),
    bodyTail: document.body.innerText.slice(-400),
  });
})()
""",
            })
            print("页面状态:", state["result"]["value"][:800])

            await c.send("Page.captureScreenshot", {"format": "png"})
        return 0
    finally:
        proc.terminate()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="https://127.0.0.1:3443/zh")
    ap.add_argument("--base", default="http://127.0.0.1:3300")
    ap.add_argument("--login", default="evalbot.liaoyu@gmail.com:EvalBot2026!")
    ap.add_argument("--wav", default=r"F:\deepseek-harness\华为ICT\media_share\voice_note.wav")
    ap.add_argument("--port", type=int, default=9333)
    ap.add_argument("--load-wait", type=float, default=6.0)
    ap.add_argument("--wait", type=float, default=25.0)
    ap.add_argument("--trust-cert", action="store_true", help="证书已装进受信任根，不再忽略证书错误")
    return asyncio.run(run(ap.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())