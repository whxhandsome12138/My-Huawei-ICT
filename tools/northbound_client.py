"""北向 API 外部客户端示例：用 API Key 调智能体，跟踪会话与工具调用。

这是 Nexent「第 5 步：智能体使用」的实物：外部系统（随访系统、门店终端、
别人的小程序）不登录平台，只拿一个 API Key，POST 一次就能拿到流式回答。

用法：
    set NEXENT_API_KEY=nexent-xxxx            # 或在 %TEMP%\nexent_api_key.txt 放一行
    python tools\\northbound_client.py --agent yaoheng_assess --query "Es2-467acf3acb6a8191d6ef 帮我解读"
    python tools\\northbound_client.py --agent yaoheng_assess --query "..." --save run.jsonl
    python tools\\northbound_client.py --usage        # 看这个 Key 被用了多少次（需 ADMIN）

接口：POST {BASE}/nb/v1/chat/run   Authorization: Bearer <API_KEY>
      {"agent_name": "<智能体名>", "query": "<问题>"}   → text/event-stream
事件：conversation_created / tool / execution_logs / model_output / final_answer / other
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_BASE = os.environ.get("NEXENT_BASE", "http://127.0.0.1:3300")
KEY_FILE = Path(os.environ.get("TEMP", ".")) / "nexent_api_key.txt"


def read_key() -> str:
    key = os.environ.get("NEXENT_API_KEY", "").strip()
    if key:
        return key
    if KEY_FILE.exists():
        line = KEY_FILE.read_text(encoding="utf-8").strip()
        if line:
            return line
    sys.exit("缺少 API Key：设置 NEXENT_API_KEY，或把 Key 写进 %TEMP%\\nexent_api_key.txt")


def run(base: str, key: str, agent: str, query: str, save: Path | None, timeout: int) -> int:
    payload = {"agent_name": agent, "query": query}
    req = urllib.request.Request(
        base.rstrip("/") + "/nb/v1/chat/run",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )
    t0 = time.time()
    raw: list[str] = []
    events: list[dict] = []
    answer: list[str] = []
    tools: list[str] = []
    conversation = None
    try:
        resp = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:400]
        print(f"[nb] HTTP {exc.code}: {detail}")
        return 1
    print(f"[nb] {resp.status} {resp.headers.get('content-type')} ← {base}/nb/v1/chat/run")
    for line in resp:
        text = line.decode("utf-8", "replace")
        raw.append(text)
        if not text.startswith("data: "):
            continue
        body = text[6:].strip()
        if not body or body == "[DONE]":
            continue
        try:
            ev = json.loads(body)
        except json.JSONDecodeError:
            continue
        events.append(ev)
        kind = ev.get("type")
        if kind == "conversation_created":
            conversation = (ev.get("content") or {}).get("conversation_id")
        elif kind == "tool":
            name = ev.get("tool_name")
            args = ev.get("tool_arguments") or {}
            short = json.dumps(args, ensure_ascii=False)[:90]
            tools.append(name or "?")
            print(f"[tool] {name}({short})")
        elif kind in ("model_output", "final_answer"):
            piece = ev.get("content") or ""
            if isinstance(piece, str) and piece:
                answer.append(piece)
    elapsed = time.time() - t0
    text = "".join(answer).strip()
    print(f"\n[nb] conversation_id = {conversation}  事件 {len(events)} 条  工具调用 {len(tools)} 次  用时 {elapsed:.1f}s")
    if text:
        print(f"[nb] 回答 {len(text)} 字：\n{text[:600]}{'…' if len(text) > 600 else ''}")
    if save:
        save.write_text("".join(raw), encoding="utf-8")
        print(f"[nb] 原始 SSE 已存：{save}")
    return 0


def usage(base: str) -> int:
    """列出租户内的 API Key 与使用次数（需要 ADMIN 权限）。"""
    import http.cookiejar

    email = os.environ.get("NEXENT_EMAIL", "evalbot.liaoyu@gmail.com")
    password = os.environ.get("NEXENT_PASSWORD", "")
    if not password:
        print("[nb] 需要 NEXENT_EMAIL / NEXENT_PASSWORD，且账号是 ADMIN")
        return 1
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def call(path: str, payload: dict | None = None) -> dict:
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(base.rstrip("/") + path, data=data,
                                     headers={"Content-Type": "application/json"},
                                     method="POST" if data else "GET")
        return json.loads(opener.open(req, timeout=30).read().decode())

    call("/api/user/signin", {"email": email, "password": password})
    info = call("/api/user/current_user_info")["data"]["user"]
    tenant = info["tenant_id"]
    rows = call(f"/api/api-keys?tenant_id={tenant}&page=1&page_size=50")["data"]["items"]
    print(f"[nb] 租户 {tenant} 共 {len(rows)} 个 Key")
    print(f"  {'access_key':20} {'owner':32} {'次数':>5}  last_used")
    for row in rows:
        print(f"  {row['access_key']:20} {row['owner_email'][:32]:32} {row['total_usage_count']:>5}  {row.get('last_used_time') or '-'}")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Nexent 北向 API 外部客户端示例")
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--agent", default="yaoheng_assess", help="智能体名（不是显示名）")
    ap.add_argument("--query", default="", help="问题")
    ap.add_argument("--save", default="", help="把原始 SSE 存成文件")
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--usage", action="store_true", help="列出 API Key 使用次数（需 ADMIN）")
    args = ap.parse_args(argv)
    if args.usage:
        return usage(args.base)
    if not args.query:
        ap.error("--query 不能为空（或用 --usage 看使用情况）")
    return run(args.base, read_key(), args.agent, args.query,
               Path(args.save) if args.save else None, args.timeout)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
