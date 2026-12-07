# -*- coding: utf-8 -*-
"""B5 落地第二步：把两个子智能体挂到主智能体 3，发布 v55。

用法（ADMIN）：
    python tools/run_as_admin.py -- C:\\Python313\\python.exe repo\\tools\\link_subagents.py --apply
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:3300/api"
TOK = Path(r"C:\Users\haixiang\AppData\Local\Temp\nexent_tok.txt").read_text(encoding="utf-8").strip()
REPO = Path(r"F:\deepseek-harness\华为ICT\repo")
AGENT_ID = 3
BASE_VERSION = 54
CAPTURE_ID, PLANNER_ID = 6, 7
CAPTURE_VERSION, PLANNER_VERSION = 3, 3
VERSION_NAME = "（发布时用 --version-name 覆盖）"
RELEASE_NOTE = "（发布时用 --release-note 覆盖）"


def api(path: str, data=None, method=None):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
    req = urllib.request.Request(BASE + path, data=body, method=method or ("POST" if body else "GET"))
    req.add_header("Authorization", "Bearer " + TOK)
    req.add_header("Cookie", "nexent_access_token=" + TOK)
    if body:
        req.add_header("Content-Type", "application/json; charset=utf-8")
    try:
        resp = urllib.request.urlopen(req, timeout=120)
        return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        return {"_http_error": exc.code, "_body": exc.read().decode("utf-8", "replace")[:600]}


def prompt_body() -> str:
    text = (REPO / "agent" / "system-prompt.md").read_text(encoding="utf-8")
    return text.split("\n---\n", 1)[1].strip() + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--base-version", type=int, default=BASE_VERSION, help="取哪个已发布版本作为字段基线")
    ap.add_argument("--capture-version", type=int, default=CAPTURE_VERSION)
    ap.add_argument("--planner-version", type=int, default=PLANNER_VERSION)
    ap.add_argument("--version-name", default=VERSION_NAME)
    ap.add_argument("--release-note", default=RELEASE_NOTE)
    args = ap.parse_args()

    full = api(f"/agent/{AGENT_ID}/versions/{args.base_version}/detail")
    if "_http_error" in full:
        print("取基线版本失败:", full)
        return 1

    new_prompt = prompt_body()
    related = [
        {"agent_id": CAPTURE_ID, "version_no": args.capture_version},
        {"agent_id": PLANNER_ID, "version_no": args.planner_version},
    ]

    print("=== 变更预览 ===")
    print(f"提示词: {len(full.get('prompt') or '')} -> {len(new_prompt)} 字符"
          f"（含【什么时候转交】: {'【什么时候转交】' in new_prompt}）")
    print(f"协作智能体: {[(r['agent_id'], r['version_no']) for r in related]}")
    tool_ids = [t["tool_id"] for t in (full.get("tools") or []) if t.get("enabled")]
    skill_ids = [s["skill_id"] for s in (full.get("skills") or []) if s.get("enabled")]

    # B5 表：主智能体只留评估主线 + 能力目录 10 个工具、3 个 Skill；其余下放给子智能体
    # P0-1 v70：加 48 search_capabilities / 49 inspect_capability（租户工具池里的新行）
    MAIN_TOOLS = [40, 41, 42, 43, 48, 49, 50, 51, 19, 3, 5, 2]   # + 随访记账/时间线（50 record_assessment / 51 subject_history）
    MAIN_SKILLS = [12, 24, 22]                       # assess-and-explain / intake / override
    pool = api("/tool/list")
    pool_ids = {t["tool_id"] for t in (pool if isinstance(pool, list) else pool.get("data") or []) if t.get("tool_id")}
    missing_t = [t for t in MAIN_TOOLS if t not in set(tool_ids) | pool_ids]
    missing_s = [s for s in MAIN_SKILLS if s not in skill_ids]
    if missing_t or missing_s:
        print(f"目标子集不在现有绑定里，停止: tools {missing_t} skills {missing_s}")
        return 1
    dropped_t = [t for t in tool_ids if t not in MAIN_TOOLS]
    dropped_s = [s for s in skill_ids if s not in MAIN_SKILLS]
    print(f"主智能体工具: {len(tool_ids)} -> {len(MAIN_TOOLS)}（下放 {dropped_t}）")
    print(f"主智能体 Skill: {len(skill_ids)} -> {len(MAIN_SKILLS)}（下放 {dropped_s}）")
    print(f"max_steps: {full.get('max_steps')}")

    if not args.apply:
        print("\n（预览模式，加 --apply 写库）")
        return 0

    payload = {
        "agent_id": AGENT_ID,
        "name": full.get("name"),
        "display_name": full.get("display_name"),
        "description": full.get("description"),
        "author": full.get("author"),
        "model_ids": full.get("model_ids"),
        "max_steps": full.get("max_steps"),
        "is_main_agent": full.get("is_main_agent"),
        "provide_run_summary": full.get("provide_run_summary"),
        "prompt": new_prompt,
        "enabled": True,
        "enabled_tool_ids": MAIN_TOOLS,
        "enabled_skill_ids": MAIN_SKILLS,
        "group_ids": full.get("group_ids"),
        "ingroup_permission": full.get("ingroup_permission"),
        "enable_context_manager": full.get("enable_context_manager"),
        "model_params_override": full.get("model_params_override"),
        "greeting_message": full.get("greeting_message"),
        "example_questions": full.get("example_questions"),
        "icon_url": full.get("icon_url"),
        "verification_config": full.get("verification_config"),
        "related_agents": related,
    }
    payload = {k: v for k, v in payload.items() if v is not None}

    res = api("/agent/update", data=payload, method="POST")
    if isinstance(res, dict) and "_http_error" in res:
        print("update 失败:", json.dumps(res, ensure_ascii=False))
        return 1
    print("\nupdate ->", json.dumps(res, ensure_ascii=False))

    pub = api(f"/agent/{AGENT_ID}/publish", data={"version_name": args.version_name, "release_note": args.release_note})
    print("publish ->", json.dumps(pub, ensure_ascii=False))

    rel = api(f"/agent/call_relationship/{AGENT_ID}")
    print("\ncall_relationship ->", json.dumps(rel, ensure_ascii=False)[:1200])
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
