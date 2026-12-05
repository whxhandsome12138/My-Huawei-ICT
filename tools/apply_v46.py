# -*- coding: utf-8 -*-
"""把 v45 升级为 v46：推新提示词 + 开人在回路 + 装收窄后的护栏规则，然后发布。

三件事一起做，因为 /agent/update 是整体覆盖：分三次推会被后一次冲掉前一次。

来源文件：
  agent/system-prompt.md           提示词正文（取 --- 之后的段落）
  _guardrail_rules_narrowed.json   收窄后的 7 条护栏规则（已用 67 条真实回答回放验证）

用法：
  python tools/apply_v46.py            # 预览要改什么
  python tools/apply_v46.py --apply    # 写库并发布
"""
from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:3300/api"
AGENT_ID = 3
BASE_VERSION = 45
NEW_VERSION_NAME = "聊愈有方 · 人在回路 + 读数兜底"
TMP = os.environ.get("TEMP", r"C:\Windows\Temp")

ROOT = Path(__file__).resolve().parent.parent
PROMPT_FILE = ROOT / "agent" / "system-prompt.md"
RULES_FILE = Path(r"F:\deepseek-harness\华为ICT\_guardrail_rules_narrowed.json")

EMAIL = "evalbot.liaoyu@gmail.com"
PASSWORD = "EvalBot2026!"


def login() -> str:
    body = json.dumps({"email": EMAIL, "password": PASSWORD}).encode()
    req = urllib.request.Request(BASE + "/user/signin", data=body, method="POST")
    req.add_header("Content-Type", "application/json; charset=utf-8")
    with urllib.request.urlopen(req, timeout=60) as r:
        cookies = r.headers.get_all("Set-Cookie") or []
    tok = ""
    for c in cookies:
        if c.startswith("nexent_access_token="):
            tok = c.split("=", 1)[1].split(";")[0]
            break
    if not tok:
        raise SystemExit("登录失败，没拿到 nexent_access_token")
    Path(TMP, "nexent_tok.txt").write_text(tok, encoding="ascii")
    return tok


def api(path: str, data=None, method=None, tok=None):
    tok = tok or Path(TMP, "nexent_tok.txt").read_text(encoding="ascii").strip()
    body = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
    req = urllib.request.Request(BASE + path, data=body,
                                 method=method or ("POST" if body else "GET"))
    req.add_header("Authorization", "Bearer " + tok)
    req.add_header("Cookie", "nexent_access_token=" + tok)
    if body:
        req.add_header("Content-Type", "application/json; charset=utf-8")
    try:
        return json.loads(urllib.request.urlopen(req, timeout=180).read().decode())
    except urllib.error.HTTPError as exc:
        return {"_http_error": exc.code, "_body": exc.read().decode("utf-8", "replace")[:800]}


def prompt_body() -> str:
    text = PROMPT_FILE.read_text(encoding="utf-8")
    return text.split("\n---\n", 1)[1].lstrip("\n").rstrip() + "\n"


def narrowed_rules() -> list:
    d = json.loads(RULES_FILE.read_text(encoding="utf-8"))
    out = []
    for r in d["rules"]:
        out.append({"name": r["name"], "pattern": r["pattern"],
                    "severity": r["severity"], "desc": r["desc"]})
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--reuse-token", action="store_true",
                    help="沿用 TEMP\\nexent_tok.txt 里的 token（配合 tools/run_as_admin.py 提权用）")
    args = ap.parse_args()

    if not args.reuse_token:
        login()
    full = api(f"/agent/{AGENT_ID}/versions/{BASE_VERSION}/detail")
    if "_http_error" in full:
        print("取 v45 失败:", full)
        return 1

    new_prompt = prompt_body()
    old_prompt = full.get("prompt") or ""
    rules = narrowed_rules()

    vc = dict(full.get("verification_config") or {})
    vc_before = json.dumps(vc, ensure_ascii=False, sort_keys=True)
    vc.update({
        "enabled": True,
        "llm_verification_enabled": True,
        "step_verification_enabled": True,
        "final_verification_enabled": True,
        "pass_score": 0.75,
        "strictness": "balanced",
        "fail_policy": "repair_then_controlled_summary",
        "max_final_rounds": 2,
        "critical_events": ["tool_result", "final_answer"],
    })
    vc["guardrail_config"] = {
        "enabled": True,
        "default_action": "pass",
        "rules": rules,
    }

    print("=== 变更预览 ===")
    print(f"提示词: {len(old_prompt)} -> {len(new_prompt)} 字符"
          f"  （新增「第二层兜底」节: {'【第二层兜底' in new_prompt}）")
    print(f"人在回路 enabled: {vc.get('enabled')}")
    print(f"critical_events: {vc.get('critical_events')}")
    print(f"护栏规则: {len(rules)} 条（原 {len((full.get('verification_config') or {}).get('guardrail_config', {}).get('rules') or [])} 条）")
    for r in rules:
        print(f"  [{r['severity']:<5}] {r['name']}")

    if not args.apply:
        print("\n（预览模式，加 --apply 写库）")
        return 0

    tool_ids = [t["tool_id"] for t in (full.get("tools") or []) if t.get("enabled")]
    skill_ids = [s["skill_id"] for s in (full.get("skills") or []) if s.get("enabled")]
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
        "enabled_tool_ids": tool_ids,
        "enabled_skill_ids": skill_ids,
        "group_ids": full.get("group_ids"),
        "ingroup_permission": full.get("ingroup_permission"),
        "enable_context_manager": full.get("enable_context_manager"),
        "model_params_override": full.get("model_params_override"),
        "greeting_message": full.get("greeting_message"),
        "example_questions": full.get("example_questions"),
        "icon_url": full.get("icon_url"),
        "verification_config": vc,
    }
    payload = {k: v for k, v in payload.items() if v is not None}

    res = api("/agent/update", data=payload, method="POST")
    if isinstance(res, dict) and "_http_error" in res:
        print("update 失败:", json.dumps(res, ensure_ascii=False)[:600])
        return 1
    print("\nupdate ->", json.dumps(res, ensure_ascii=False)[:300])

    pub = api(f"/agent/{AGENT_ID}/publish", data={
        "version_name": NEW_VERSION_NAME,
        "release_note": ("推入第二层读数兜底（17 项全量读数表）；开启人在回路"
                         "（tool_result + final_answer，pass_score 0.75）；"
                         "装 7 条收窄护栏规则（已用 67 条真实回答回放，误杀 1/67）"),
    })
    print("publish ->", json.dumps(pub, ensure_ascii=False)[:400])

    ver = api(f"/agent/{AGENT_ID}/versions?page=1&page_size=5")
    rows = ver if isinstance(ver, list) else (ver.get("data") or [])
    for row in rows[:5]:
        print(f"  v{row.get('version_no')} {row.get('version_name')} "
              f"published={row.get('is_published')} {row.get('create_time')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
