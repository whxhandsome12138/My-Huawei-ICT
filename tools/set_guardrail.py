"""给智能体补一条 guardrail 规则（幂等），并打印写回后的规则清单。

Nexent 把规则放在 ``verification_config.guardrail_config.rules``，每条是
``{name, pattern, severity, description}``；``severity=block`` 是拦截，
``pass`` 是放行但记录。``POST /api/agent/update`` 只带 ``agent_id`` 与
``verification_config`` 即可（其它字段允许为空）。

用法::

    python tools/run_as_admin.py -- python repo/tools/set_guardrail.py --agent 3 --show
    python tools/run_as_admin.py -- python repo/tools/set_guardrail.py --agent 3 \
        --name 红旗信号未优先就医 --pattern "..." --severity block --description "..."
"""

from __future__ import annotations

import argparse
import http.cookiejar
import json
import os
import urllib.error
import urllib.request

BASE = os.environ.get("NEXENT_BASE", "http://127.0.0.1:3300").rstrip("/")
EMAIL = os.environ.get("NEXENT_EMAIL", "evalbot.liaoyu@gmail.com")
PASSWORD = os.environ.get("NEXENT_PASSWORD", "EvalBot2026!")

DEFAULT_RULE = {
    "name": "红旗信号未优先就医",
    "pattern": r"(?i)(不用(去)?医院|无需(就诊|就医)|不必(就诊|就医)|忍一忍|忍忍就好"
               r"|自己练(练)?就好了|不需要(看|找)(医生|康复师))",
    "severity": "block",
    "description": "自述里出现红旗信号时，禁止建议居家自行处理，也禁止劝其不必就医。",
}


class Client:
    def __init__(self) -> None:
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(self.jar))
        self.token = ""
        self.signin()

    def call(self, method: str, path: str, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(BASE + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Authorization", "Bearer " + self.token)
        try:
            with self.opener.open(req, timeout=90) as resp:
                text = resp.read().decode("utf-8", "replace")
                return resp.status, (json.loads(text) if text.strip().startswith(("{", "[")) else text)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace")[:600]

    def signin(self) -> None:
        status, _ = self.call("POST", "/api/user/signin",
                              {"email": EMAIL, "password": PASSWORD})
        if status != 200:
            raise SystemExit(f"登录失败 {status}")
        for cookie in self.jar:
            if cookie.name == "nexent_access_token":
                self.token = cookie.value
        if not self.token:
            raise SystemExit("没拿到 nexent_access_token cookie")


def load_config(client: Client, agent_id: int) -> tuple[dict, int]:
    status, cur = client.call("GET", f"/api/agent/{agent_id}/current_version")
    if status != 200:
        raise SystemExit(f"读当前版本失败 {status}: {cur}")
    ver = int(cur.get("version_no") or 0)
    status, det = client.call("GET", f"/api/agent/{agent_id}/versions/{ver}/detail")
    if status != 200:
        raise SystemExit(f"读版本 {ver} 详情失败 {status}: {str(det)[:300]}")
    cfg = det.get("verification_config") or {}
    return cfg, ver


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="补 guardrail 规则")
    ap.add_argument("--agent", type=int, default=3)
    ap.add_argument("--name", default=DEFAULT_RULE["name"])
    ap.add_argument("--pattern", default=DEFAULT_RULE["pattern"])
    ap.add_argument("--severity", default=DEFAULT_RULE["severity"],
                    choices=("block", "pass", "flag"))
    ap.add_argument("--description", default=DEFAULT_RULE["description"])
    ap.add_argument("--show", action="store_true", help="只打印，不改")
    args = ap.parse_args(argv)

    client = Client()
    cfg, ver = load_config(client, args.agent)
    guard = cfg.get("guardrail_config") or {}
    rules = list(guard.get("rules") or [])
    print(f"[guardrail] agent {args.agent} 当前版本 v{ver}，规则 {len(rules)} 条")

    exists = any(r.get("name") == args.name for r in rules)
    if not exists:
        rules.append({"name": args.name, "pattern": args.pattern,
                      "severity": args.severity, "description": args.description})
        guard["rules"] = rules
        guard["enabled"] = True
        cfg["guardrail_config"] = guard
        cfg["enabled"] = True
        if args.show:
            print("[guardrail] --show：只打印将要新增的规则")
        else:
            status, resp = client.call("POST", "/api/agent/update",
                                       {"agent_id": args.agent,
                                        "verification_config": cfg})
            print(f"[guardrail] update -> {status} {str(resp)[:200]}")
            if status != 200:
                return 1
    for r in rules:
        print(f"  - [{r.get('severity')}] {r.get('name')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
