# -*- coding: utf-8 -*-
"""B5 落地：在 Nexent 建两个子智能体（素材质检员 / 对比与随访），发布后挂到主智能体 3。

用法（需要 ADMIN 权限，请用 tools/run_as_admin.py 包一层）：
    python tools/run_as_admin.py -- C:\\Python313\\python.exe repo\\tools\\setup_subagents.py --apply
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:3300/api"
TOK = Path(r"C:\Users\haixiang\AppData\Local\Temp\nexent_tok.txt").read_text(encoding="utf-8").strip()
REPO = Path(r"F:\deepseek-harness\华为ICT\repo")
MAIN_AGENT_ID = 3
GROUP_ID = 2

SPECS = [
    {
        "name": "yaoheng_capture",
        "display_name": "聊愈有方 · 素材质检员",
        "description": "判断自拍视频或照片能不能用于动作评估，给重拍动作；需要时一次生成康复师版与居家版两份报告。",
        "prompt_file": REPO / "agent" / "subagents" / "capture_agent.md",
        "tools": [45, 46, 47],
        "skills": [25],
        "max_steps": 8,
    },
    {
        "name": "yaoheng_planner",
        "display_name": "聊愈有方 · 对比与随访",
        "description": "把 1–5 条记录并排比较，先讲可比性再讲差异；说明哪些结论给不了，不给训练处方。",
        "prompt_file": REPO / "agent" / "subagents" / "planner_agent.md",
        "tools": [44, 43, 40],
        "skills": [15, 23],
        "max_steps": 10,
    },
]


def call(path: str, data=None, method=None):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
    req = urllib.request.Request(BASE + path, data=body, method=method or ("POST" if body else "GET"))
    req.add_header("Authorization", "Bearer " + TOK)
    req.add_header("Cookie", "nexent_access_token=" + TOK)
    if body:
        req.add_header("Content-Type", "application/json; charset=utf-8")
    try:
        resp = urllib.request.urlopen(req, timeout=120)
        return resp.status, json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def prompt_body(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    parts = text.split("\n---\n", 1)
    if len(parts) != 2:
        raise SystemExit(f"{path.name} 里没有 --- 分隔线")
    return parts[1].strip() + "\n"


def find_agent(name: str):
    st, d = call("/agent/list")
    if st != 200:
        raise SystemExit(f"list failed {st}")
    items = d if isinstance(d, list) else (d.get("data") or [])
    for a in items:
        if a.get("name") == name:
            return a
    return None


def upsert(spec: dict, apply: bool) -> int:
    existing = find_agent(spec["name"])
    payload = {
        "name": spec["name"],
        "display_name": spec["display_name"],
        "description": spec["description"],
        "author": "evalbot.liaoyu@gmail.com",
        "model_ids": [1],
        "max_steps": spec["max_steps"],
        "is_main_agent": False,
        "prompt": prompt_body(spec["prompt_file"]),
        "enabled": True,
        "group_ids": [GROUP_ID],
        "enabled_tool_ids": spec["tools"],
        "enabled_skill_ids": spec["skills"],
        "model_params_override": {"1": {"temperature": 0.1}},
        "enable_context_manager": True,
    }
    if existing:
        payload["agent_id"] = existing["agent_id"]
        print(f"  {spec['name']}: 已存在 agent_id={existing['agent_id']}，改为更新")
    else:
        print(f"  {spec['name']}: 不存在，新建")
    if not apply:
        print(f"    tools={spec['tools']} skills={spec['skills']} steps={spec['max_steps']} prompt={len(payload['prompt'])} 字符")
        return existing["agent_id"] if existing else 0
    st, d = call("/agent/update", payload, "POST")
    print("    update ->", st, json.dumps(d, ensure_ascii=False)[:200])
    if st != 200:
        raise SystemExit("创建/更新失败")
    aid = d.get("agent_id") or payload.get("agent_id")
    st, d2 = call(f"/agent/{aid}/publish", {"version_name": "v1 首次发布", "release_note": "B5 子智能体：只带职责内的工具与 Skill"}, "POST")
    print("    publish ->", st, json.dumps(d2, ensure_ascii=False)[:200])
    return aid


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    ids = {}
    print("== 子智能体")
    for spec in SPECS:
        ids[spec["name"]] = upsert(spec, args.apply)
    print(json.dumps(ids, ensure_ascii=False))

    if not args.apply:
        print("\n（dry-run，未写入）")
        return

    Path(r"F:\deepseek-harness\华为ICT\_subagent_ids.json").write_text(
        json.dumps(ids, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("\n已写入 _subagent_ids.json")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
