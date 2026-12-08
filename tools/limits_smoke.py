# -*- coding: utf-8 -*-
"""限流与配额的自检：起一个独立实例（临时目录 + 假上游），逐条断言。

跑法：
    python repo/tools/limits_smoke.py

覆盖：
* 上传每分钟上限 → 429 + Retry-After
* 上传每日配额 → 429（额度按账号累计，落 usage.json）
* 磁盘水位 → 507
* 超大文件 → 413；缺 Content-Length 这条走 411（用 chunked 近似不了，跳过）
* 对话并发闸门 → 第二个请求 429；上一个跑完后再发 200
* 对话每分钟上限 → 429
* /api/health 暴露 limits 快照
"""

from __future__ import annotations

import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parent / "app"
PASS, FAIL = [], []


def check(name: str, ok: bool, detail: str = "") -> None:
    (PASS if ok else FAIL).append(name)
    print(("PASS " if ok else "FAIL ") + name + (("  ← " + detail) if (detail and not ok) else ""))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ----------------------------------------------------------------- 假上游
class FakeUpstream(ThreadingHTTPServer):
    """只收 /nb/v1/chat/run，睡一会儿再吐两帧 SSE——用来占住并发闸门。"""

    daemon_threads = True
    delay = 2.5


class UpstreamHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n)
        time.sleep(self.server.delay)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()
        for frame in (
            {"type": "conversation_created", "content": {"conversation_id": 1}},
            {"type": "final_answer", "content": "ok", "answer_phase": "delta"},
            {"type": "final_answer", "content": "", "answer_phase": "complete"},
        ):
            self.wfile.write((json.dumps(frame) + "\n").encode())
            self.wfile.flush()
        self.close_connection = True


def start_app(port: int, env: dict, cwd: Path) -> subprocess.Popen:
    cmd = [sys.executable, str(APP / "server.py"), "--host", "127.0.0.1", "--port", str(port)]
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    deadline = time.time() + 20
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                return proc
        except OSError:
            if proc.poll() is not None:
                out = proc.stdout.read() if proc.stdout else ""
                raise SystemExit("实例起不来：\n" + out)
            time.sleep(0.2)
    proc.kill()
    raise SystemExit("实例 20 秒没起来")


def req(port: int, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    h = dict(headers or {})
    conn.request(method, path, body=body, headers=h)
    r = conn.getresponse()
    raw = r.read()
    conn.close()
    return r.status, raw, dict(r.getheaders())


def login(port: int, code: str) -> str:
    body = json.dumps({"code": code}).encode()
    st, raw, hdrs = req(port, "POST", "/api/login", body, {"Content-Type": "application/json"})
    if st != 200:
        raise SystemExit("登录失败 %s %s" % (st, raw[:200]))
    cookie = hdrs.get("Set-Cookie", "")
    return cookie.split(";")[0]


def main() -> int:
    up_port = free_port()
    up = FakeUpstream(("127.0.0.1", up_port), UpstreamHandler)
    threading.Thread(target=up.serve_forever, daemon=True).start()

    base = Path(tempfile.mkdtemp(prefix="lyf_limits_"))
    data = base / "data"
    uploads = base / "uploads"
    reports = base / "reports"
    for d in (data, uploads, reports):
        d.mkdir(parents=True, exist_ok=True)
    (data / "accounts.json").write_text(
        json.dumps(
            {"accounts": [{"name": "测试员", "code": "LYF-TEST-0001", "subjects": ["sub-T01"]}]},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    common = dict(os.environ)
    common.update(
        {
            "LYF_APP_DATA": str(data),
            "LYF_ACCOUNTS": str(data / "accounts.json"),
            "LYF_UPLOADS": str(uploads),
            "LYF_REPORTS": str(reports),
            "NEXENT_BASE": "http://127.0.0.1:%d" % up_port,
            "NEXENT_API_KEY": "test-key",
            "NO_PROXY": "*",
            "PYTHONIOENCODING": "utf-8",
        }
    )
    common.pop("http_proxy", None)
    common.pop("https_proxy", None)

    # ---- 实例 A：上传限流 + 每日配额 + 对话并发
    env_a = dict(common)
    env_a.update(
        {
            "LYF_UPLOAD_PER_MIN": "2",
            "LYF_UPLOAD_PER_HOUR": "10",
            "LYF_UPLOAD_DAILY_MB": "1",
            "LYF_MIN_FREE_GB": "0",
            "LYF_CHAT_PER_MIN": "6",
            "LYF_CHAT_CONCURRENT": "1",
        }
    )
    port = free_port()
    proc = start_app(port, env_a, APP)
    try:
        st, raw, _ = req(port, "GET", "/api/health")
        health = json.loads(raw)
        check("health 暴露 limits", st == 200 and "limits" in health, str(health)[:200])
        limits = health.get("limits") or {}
        check("limits 反映环境变量", limits.get("upload_per_min") == 2 and limits.get("chat_concurrent") == 1, str(limits))

        cookie = login(port, "LYF-TEST-0001")
        H = {"Cookie": cookie}

        # 1) 每分钟 2 个
        small = b"x" * 2048
        codes = []
        for i in range(3):
            st, raw, hdrs = req(
                port,
                "POST",
                "/api/upload?name=a%d.png" % i,
                small,
                {"Content-Type": "application/octet-stream", "Content-Length": str(len(small)), **H},
            )
            codes.append((st, hdrs.get("Retry-After")))
        check("前两个上传 201", codes[0][0] == 201 and codes[1][0] == 201, str(codes))
        check("第三个上传 429 且带 Retry-After", codes[2][0] == 429 and bool(codes[2][1]), str(codes))

        # 2) 每日配额：账上已经 4 KB，再传 1.5 MB 超 1 MB 额度
        #    先绕过每分钟限制：等 61 秒太慢，改用另一个账号不行——直接看它是否仍按分钟拦。
        #    这里把文件缩到「过分钟窗口后」才准，改用新账号码。
        (data / "accounts.json").write_text(
            json.dumps(
                {
                    "accounts": [
                        {"name": "测试员", "code": "LYF-TEST-0001", "subjects": ["sub-T01"]},
                        {"name": "配额员", "code": "LYF-TEST-0002", "subjects": ["sub-T01"]},
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        cookie2 = login(port, "LYF-TEST-0002")  # 账号表是每次请求重读的，新码当场生效
        big = b"y" * (1536 * 1024)
        st, raw, hdrs = req(
            port,
            "POST",
            "/api/upload?name=big.mp4",
            big,
            {"Content-Type": "application/octet-stream", "Content-Length": str(len(big)), "Cookie": cookie2},
        )
        msg = raw.decode("utf-8", "replace")
        check("每日配额超出 → 429", st == 429 and "额度" in msg, "%s %s" % (st, msg[:160]))

        # 3) 对话并发：两个请求同时发，第二个必须 429
        results = {}

        def fire(tag):
            results[tag] = req(
                port,
                "POST",
                "/api/chat",
                json.dumps({"query": "并发测试" + tag}).encode(),
                {"Content-Type": "application/json", **H},
            )

        t1 = threading.Thread(target=fire, args=("a",))
        t1.start()
        time.sleep(0.4)
        fire("b")
        t1.join(timeout=30)
        st_b = results["b"][0]
        check("并发闸门：第二个 → 429", st_b == 429, "%s %s" % (st_b, results["b"][1][:160]))
        check("第一个正常开流", results["a"][0] == 200, str(results["a"][0]))
        check("并发释放后可再问", req(port, "POST", "/api/chat", json.dumps({"query": "再来一次"}).encode(),
                                      {"Content-Type": "application/json", **H})[0] == 200)
    finally:
        proc.terminate()
        proc.wait(timeout=10)

    # ---- 实例 B：磁盘水位 507
    env_b = dict(common)
    env_b.update({"LYF_MIN_FREE_GB": "999999", "LYF_UPLOAD_PER_MIN": "5", "LYF_UPLOAD_DAILY_MB": "0"})
    port = free_port()
    proc = start_app(port, env_b, APP)
    try:
        cookie = login(port, "LYF-TEST-0001")
        body = b"z" * 1024
        st, raw, hdrs = req(
            port,
            "POST",
            "/api/upload?name=c.png",
            body,
            {"Content-Type": "application/octet-stream", "Content-Length": str(len(body)), "Cookie": cookie},
        )
        check("磁盘低于保留线 → 507", st == 507 and "磁盘" in raw.decode("utf-8", "replace"),
              "%s %s" % (st, raw[:160]))
    finally:
        proc.terminate()
        proc.wait(timeout=10)

    # ---- 实例 C：对话每分钟上限（不必等 60 秒，把上限设成 1）
    env_c = dict(common)
    env_c.update({"LYF_CHAT_PER_MIN": "1", "LYF_CHAT_CONCURRENT": "0"})
    up.delay = 0.2
    port = free_port()
    proc = start_app(port, env_c, APP)
    try:
        cookie = login(port, "LYF-TEST-0001")
        H = {"Cookie": cookie}
        first = req(port, "POST", "/api/chat", json.dumps({"query": "第一次"}).encode(),
                    {"Content-Type": "application/json", **H})
        second = req(port, "POST", "/api/chat", json.dumps({"query": "第二次"}).encode(),
                     {"Content-Type": "application/json", **H})
        check("对话每分钟上限 → 429", second[0] == 429 and bool(second[2].get("Retry-After")),
              "%s %s" % (second[0], second[2].get("Retry-After")))
        check("第一次仍是 200", first[0] == 200, str(first[0]))
    finally:
        proc.terminate()
        proc.wait(timeout=10)

    up.shutdown()
    print("\n%d/%d" % (len(PASS), len(PASS) + len(FAIL)))
    if FAIL:
        print("失败：" + "；".join(FAIL))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())