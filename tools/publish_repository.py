# -*- coding: utf-8 -*-
"""把指定版本重新上架到应用市场（图标 + 上架条目 + 状态置 shared）。

需要 ADMIN 角色，用法：
    python tools\\run_as_admin.py -- python tools\\publish_repository.py --version 26

已有的 repository 条目会复用（同 agent_id），只把 version_no 换掉，
避免市场里出现同一个智能体的两条重复条目。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
import uuid

for _k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
    os.environ.pop(_k, None)
os.environ["NO_PROXY"] = "*"

BASE = "http://127.0.0.1:3300"
AGENT_ID = 3
ICON = r"E:\study\3u\ICT\test\My-Huawei-ICT\agent\dist\agent-icon.png"
TAGS = ["康复评估", "动作分析", "KIMORE", "居家训练", "可解释"]
CONTENT = (
    "读取 KIMORE 历史动作记录，解释 17 项运动学特征，指出患者与参照人群的差异。"
    "同一份数据两套说法：治疗师看完整特征名、参照中位数与判定口径；"
    "居家训练者看人话解释，只讲偏大偏小、不打分、不给处方。"
    "也能检查自拍视频/照片能否用于评估（亮度、清晰度、稳定性、人体覆盖、分辨率、时长）。"
    "只做记录解读与素材质检，不做诊断、不评疗效。"
)


def token() -> str:
    return open(os.path.join(os.environ["TEMP"], "nexent_tok.txt"), encoding="utf-8").read().strip()


def api(path: str, method: str = "GET", body=None, tok: str = ""):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method, headers={
        "Authorization": f"Bearer {tok}",
        "Cookie": f"nexent_access_token={tok}",
        "Content-Type": "application/json; charset=utf-8",
    })
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")[:400]


def upload_icon(version: int, tok: str):
    data = open(ICON, "rb").read()
    b = "----dsh" + uuid.uuid4().hex
    body = (f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"agent-icon.png\"\r\n"
            f"Content-Type: image/png\r\n\r\n").encode() + data + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(
        f"{BASE}/api/repository/agent/{AGENT_ID}/versions/{version}/icon",
        data=body, method="POST",
        headers={"Authorization": f"Bearer {tok}", "Cookie": f"nexent_access_token={tok}",
                 "Content-Type": f"multipart/form-data; boundary={b}"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")[:400]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", type=int, required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    tok = token()

    st, me = api("/api/user/session", tok=tok)
    role = ""
    if st == 200:
        user = me.get("data", me)
        role = (user or {}).get("role", "")
        print(f"当前用户 role={role}")
    if role and role != "ADMIN":
        print("[err] 需要 ADMIN 角色，请用 run_as_admin.py 包一层")
        return 1
    if not role:
        print("  （没读到角色，直接尝试；失败会返回 403）")

    st, icon = upload_icon(args.version, tok)
    print(f"上传图标 {st} {str(icon)[:160]}")
    if st not in (200, 201):
        return 1
    icon_url = icon.get("icon_url") or icon.get("data", {}).get("icon_url") or ""
    if not icon_url:
        print(f"[err] 没拿到 icon_url：{icon}")
        return 1

    st, mine = api("/api/repository/agent/mine", tok=tok)
    existing = None
    if st == 200:
        for it in mine.get("items", []):
            if it.get("agent_id") == AGENT_ID:
                for ri in it.get("repository_info") or []:
                    existing = ri.get("agent_repository_id")
    print(f"已有条目 = {existing}")

    payload = {"icon_url": icon_url, "tags": TAGS, "content": CONTENT,
               "tool_count": 7, "downloads": 0}
    if args.dry_run:
        print("[dry-run]", json.dumps(payload, ensure_ascii=False)[:300])
        return 0

    st, created = api(f"/api/repository/agent/{AGENT_ID}/versions/{args.version}",
                      method="POST", body=payload, tok=tok)
    print(f"建上架条目 {st} {str(created)[:200]}")
    if st not in (200, 201):
        return 1
    repo_id = created.get("agent_repository_id") or created.get("id") or existing

    st, upd = api(f"/api/repository/agent/{repo_id}/status", method="PATCH",
                  body={"status": "shared", "version_no": args.version,
                        "reject_reason": "", "reviewed_by": ""}, tok=tok)
    print(f"置 shared {st} {str(upd)[:200]}")
    if st not in (200, 204):
        print("  （状态没改成，条目可能已在审核中，去市场看一眼）")

    st, mine = api("/api/repository/agent/mine", tok=tok)
    if st == 200:
        for it in mine.get("items", []):
            if it.get("agent_id") == AGENT_ID:
                print("最终:", json.dumps(it.get("repository_info"), ensure_ascii=False))
                print("current_version_no:", it.get("current_version_no"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
