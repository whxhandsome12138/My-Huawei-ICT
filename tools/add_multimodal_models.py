# -*- coding: utf-8 -*-
"""给 Nexent 租户配好三个多模态槽位：图片(vlm) + 视频(vlm3) + 音频(vlm4)。

背景（已从 Nexent 源码确认）：
  - backend/management/services/agent/preparation/tools.py
      AnalyzeImageTool  -> get_vlm_adapter(..., slot="vlm")
      AnalyzeVideoTool  -> get_vlm_adapter(..., slot="vlm3")
      AnalyzeAudioTool  -> get_vlm_adapter(..., slot="vlm4")   ← 注意是 vlm4，不是 vlm3
  - backend/contracts/constants/constants.py:260
      MODEL_CONFIG_MAPPING = {'llm':'LLM_ID', ..., 'vlm':'VLM_ID', 'vlm2':'VLM2_ID',
                              'vlm3':'VLM3_ID', 'vlm4':'VLM4_ID', ...}

  只配 vlm3 时，图片和视频能用、音频会报「音频理解模型未配置」。

用法（需 ADMIN，走 tools/run_as_admin.py 提权）：
    $env:SILICONFLOW_API_KEY = "sk-..."
    python tools/run_as_admin.py -- python tools/add_multimodal_models.py --apply
不加 --apply 只打印将要创建的内容。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:3300/api"
TMP = os.environ.get("TEMP", r"C:\Windows\Temp")

# 从环境变量读，不要把真实 key 写进仓库。
# PowerShell: $env:SILICONFLOW_API_KEY = "sk-..."
SF_KEY = os.environ.get("SILICONFLOW_API_KEY", "").strip()
SF_BASE = os.environ.get("SILICONFLOW_BASE_URL", "https://api.siliconflow.cn/v1/")

WANTED = [
    {
        "model_factory": "silicon",
        "model_name": "Qwen/Qwen3-VL-8B-Instruct",
        "model_type": "vlm",          # -> 图片理解
        "api_key": SF_KEY,
        "base_url": SF_BASE,
        "max_tokens": 8192,
        "display_name": "Qwen3-VL-8B（图片理解）",
        "ssl_verify": True,
    },
    {
        "model_factory": "silicon",
        "model_name": "Qwen/Qwen3-Omni-30B-A3B-Instruct",
        "model_type": "vlm3",         # -> 视频理解
        "api_key": SF_KEY,
        "base_url": SF_BASE,
        "max_tokens": 8192,
        "display_name": "Qwen3-Omni-30B（视频理解）",
        "ssl_verify": True,
    },
    {
        "model_factory": "silicon",
        "model_name": "Qwen/Qwen3-Omni-30B-A3B-Instruct",
        "model_type": "vlm4",         # -> 音频理解（AnalyzeAudioTool 用 vlm4 槽位）
        "api_key": SF_KEY,
        "base_url": SF_BASE,
        "max_tokens": 8192,
        "display_name": "Qwen3-Omni-30B（音频理解）",
        "ssl_verify": True,
    },
]


def tok() -> str:
    return open(os.path.join(TMP, "nexent_tok.txt"), encoding="ascii").read().strip()


def call(path: str, data=None, method=None):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
    req = urllib.request.Request(BASE + path, data=body, method=method or ("POST" if body else "GET"))
    t = tok()
    req.add_header("Authorization", "Bearer " + t)
    req.add_header("Cookie", "nexent_access_token=" + t)
    if body:
        req.add_header("Content-Type", "application/json; charset=utf-8")
    try:
        return json.loads(urllib.request.urlopen(req, timeout=180).read().decode())
    except urllib.error.HTTPError as exc:
        return {"_http_error": exc.code, "_body": exc.read().decode("utf-8", "replace")[:600]}
    except Exception as exc:  # noqa: BLE001
        return {"_error": str(exc)}


def existing() -> dict:
    """返回 {(model_type, model_name): model_id}"""
    d = call("/model/list")
    out = {}
    for m in d.get("data", []) or []:
        out[(m.get("model_type"), m.get("model_name"))] = m.get("model_id")
    return out


def main() -> int:
    apply = "--apply" in sys.argv
    if not SF_KEY:
        print("缺少 SILICONFLOW_API_KEY。先设置环境变量再跑：", file=sys.stderr)
        print(r'  $env:SILICONFLOW_API_KEY = "sk-..."', file=sys.stderr)
        return 2
    have = existing()
    print("现有模型：")
    for (mt, mn), mid in sorted(have.items(), key=lambda x: x[1] or 0):
        print(f"  id={mid} type={mt} name={mn}")

    todo = [w for w in WANTED if (w["model_type"], w["model_name"]) not in have]
    if not todo:
        print("\n三个多模态槽位（vlm / vlm3 / vlm4）都已配好，无需创建。")
        return 0

    print("\n待创建：")
    for w in todo:
        print(f"  type={w['model_type']} name={w['model_name']} display={w['display_name']}")
    if not apply:
        print("\n（预览模式，加 --apply 才真正创建）")
        return 0

    for w in todo:
        res = call("/model/create", w)
        print(f"\n创建 {w['model_name']} -> {json.dumps(res, ensure_ascii=False)[:300]}")

    print("\n创建后模型列表：")
    for (mt, mn), mid in sorted(existing().items(), key=lambda x: x[1] or 0):
        print(f"  id={mid} type={mt} name={mn}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
