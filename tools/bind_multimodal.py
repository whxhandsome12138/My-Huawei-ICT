# -*- coding: utf-8 -*-
"""把多模态工具（analyze_image / analyze_video）绑到 agent 3，并发布新版本。

为什么单独写一个脚本：
    tools/push_prompt.py 只推提示词，工具列表是"沿用旧版"（ids_from(full["tools"])）。
    绑新工具必须显式把 tool_id 加进去，否则更新会把多模态工具又冲掉。

用法：
    python tools/bind_multimodal.py            # 预览
    python tools/bind_multimodal.py --apply    # 绑定并发布
"""
from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request

TMP = os.environ.get("TEMP", r"C:\Windows\Temp")
BASE = "http://127.0.0.1:3300/api"
TENANT = "0fabd690-5574-411e-a12f-8ab5c9c4374e"
AGENT_ID = 3

# 要绑上的多模态工具（tool_id -> 名字，名字仅用于打印）
WANT = {3: "analyze_image", 5: "analyze_video", 2: "analyze_audio"}

# 自建 MCP 新增的工具不会自动进入 enabled_tool_ids，要显式补。
# 47 = dual_report（v1.3 起带数据库定位与 PDF 输出）
EXTRA = {47: "dual_report"}


def token() -> str:
    return open(os.path.join(TMP, "nexent_tok.txt"), encoding="ascii").read().strip()


def api(path: str, data=None, method=None):
    tok = token()
    body = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
    req = urllib.request.Request(BASE + path, data=body, method=method or ("POST" if body else "GET"))
    req.add_header("Authorization", "Bearer " + tok)
    req.add_header("Cookie", "nexent_access_token=" + tok)
    if body:
        req.add_header("Content-Type", "application/json; charset=utf-8")
    try:
        return json.loads(urllib.request.urlopen(req, timeout=120).read().decode())
    except urllib.error.HTTPError as exc:
        return {"_http_error": exc.code, "_body": exc.read().decode("utf-8", "replace")[:600]}


def current_agent() -> dict:
    items = api(f"/agent/list?tenant_id={TENANT}")
    rows = items if isinstance(items, list) else items.get("data") or []
    for row in rows:
        if row.get("agent_id") == AGENT_ID:
            return row
    raise SystemExit("没找到 agent 3")


def detail(version_no: int) -> dict:
    res = api(f"/agent/{AGENT_ID}/versions/{version_no}/detail")
    data = res.get("data") if isinstance(res, dict) else None
    return data or (res if isinstance(res, dict) else {})


def ids_from(rows, key: str) -> list:
    out = []
    for row in rows or []:
        if isinstance(row, dict):
            val = row.get(key)
            if val is not None:
                out.append(val)
        else:
            out.append(row)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--no-publish", action="store_true", help="只更新草稿，不发布新版本")
    ap.add_argument("--version-name", default="")
    args = ap.parse_args()

    row = current_agent()
    ver = row.get("current_version_no") or 1
    full = detail(ver)
    tool_ids = ids_from(full.get("tools"), "tool_id")
    skill_ids = ids_from(full.get("skills"), "skill_id")

    print(f"agent={row.get('display_name')} v{ver} published={row.get('is_published')}")
    print("现有工具:", tool_ids)
    print("现有技能:", skill_ids)

    new_ids = list(dict.fromkeys(tool_ids + list(WANT) + list(EXTRA)))
    added = [t for t in new_ids if t not in tool_ids]
    names = {**WANT, **EXTRA}
    print("将新增工具:", [(t, names.get(t, "?")) for t in added] or "（已全部绑定）")

    if not args.apply:
        return 0

    payload = {
        "agent_id": AGENT_ID,
        "name": row.get("name") or full.get("name"),
        "display_name": row.get("display_name") or full.get("display_name"),
        "description": row.get("description") or full.get("description"),
        "author": row.get("author") or full.get("author"),
        "model_ids": row.get("model_ids") or full.get("model_ids"),
        "max_steps": full.get("max_steps") or row.get("max_steps"),
        "is_main_agent": row.get("is_main_agent"),
        "provide_run_summary": full.get("provide_run_summary"),
        "prompt": full.get("prompt") or "",
        "enabled": True,
        "enabled_tool_ids": new_ids,
        "enabled_skill_ids": skill_ids,
        "group_ids": full.get("group_ids") or row.get("group_ids"),
        "ingroup_permission": row.get("ingroup_permission"),
        "enable_context_manager": full.get("enable_context_manager"),
        "model_params_override": full.get("model_params_override"),
        "greeting_message": full.get("greeting_message"),
        "example_questions": full.get("example_questions"),
        "icon_url": row.get("icon_url") or full.get("icon_url"),
    }
    payload = {k: v for k, v in payload.items() if v is not None}

    res = api("/agent/update", data=payload, method="POST")
    print("update ->", json.dumps(res, ensure_ascii=False)[:300])
    if "_http_error" in res:
        return 1

    if args.no_publish:
        print("（--no-publish：只更新，未发布）")
        return 0

    vname = args.version_name or f"聊愈有方 · 接入多模态-{ver + 1}"
    pub = api(
        f"/agent/{AGENT_ID}/publish",
        data={
            "version_name": vname,
            "release_note": "双份报告升级：康复师版加数据库定位与同批分位，居家版加素材整改与就诊前建议，两份各输出 PDF",
        },
        method="POST",
    )
    print("publish ->", json.dumps(pub, ensure_ascii=False)[:300])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
