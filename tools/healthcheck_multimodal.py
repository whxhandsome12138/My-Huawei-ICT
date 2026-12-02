# -*- coding: utf-8 -*-
"""对多模态模型做平台侧连通性检查（需 ADMIN）。

用法：
    python tools/run_as_admin.py -- python tools/healthcheck_multimodal.py
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:3300/api"
TMP = os.environ.get("TEMP", r"C:\Windows\Temp")


def tok() -> str:
    return open(os.path.join(TMP, "nexent_tok.txt"), encoding="ascii").read().strip()


def call(path: str, data=None):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
    req = urllib.request.Request(BASE + path, data=body, method="POST" if body else "GET")
    t = tok()
    req.add_header("Authorization", "Bearer " + t)
    req.add_header("Cookie", "nexent_access_token=" + t)
    if body:
        req.add_header("Content-Type", "application/json; charset=utf-8")
    try:
        return json.loads(urllib.request.urlopen(req, timeout=300).read().decode())
    except urllib.error.HTTPError as exc:
        return {"_http_error": exc.code, "_body": exc.read().decode("utf-8", "replace")[:600]}
    except Exception as exc:  # noqa: BLE001
        return {"_error": str(exc)}


def main() -> int:
    d = call("/model/list")
    targets = [
        (m["model_id"], m["model_type"], m.get("display_name") or m["model_name"])
        for m in d.get("data", []) or []
        if m.get("model_type") in ("vlm", "vlm2", "vlm3", "vlm4")
    ]
    if not targets:
        print("没有多模态模型。")
        return 1
    for mid, mt, mn in targets:
        # 平台的 healthcheck 用 query 参数（display_name + model_type），不是 body
        q = urllib.parse.urlencode({"display_name": mn, "model_type": mt})
        res = call(f"/model/healthcheck?{q}", {})
        print(f"id={mid} type={mt} {mn}\n  -> {json.dumps(res, ensure_ascii=False)[:400]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
