# -*- coding: utf-8 -*-
"""给 Nexent 租户加一个语音识别（STT）模型，填上「模型设置 → 语音识别模型」槽位。

背景（已从平台目录接口确认，2026-12-07）：
  - 语音识别模型在模型目录里只有两家 provider 提供：
      dashscope  / paraformer-realtime-v2  / model_factory "DashScope-STT"
                 base_url wss://dashscope.aliyuncs.com/api-ws/v1/realtime
                 requires_appid=false, requires_access_token=false  → 只要 API Key
      volcengine / speech_istreaming        / model_factory "VolcEngine-STT"
                 base_url https://ark.cn-beijing.volces.com/api/v3/
                 requires_appid=true,  requires_access_token=true   → 要 AppID + Access Token
  - 硅基流动（silicon）的模型目录里没有 stt 类型，所以不能拿现在 vlm3/vlm4 的 key 顶替。
  - 平台的「默认配置」是按槽位自动取值的（没有 is_default 字段），新增 STT 模型后
    调一次 POST /model/backfill_defaults 让它进默认配置。

凭据从环境变量读，不要写进仓库：
    $env:DASHSCOPE_API_KEY = "sk-..."                      # 走 dashscope
    $env:VOLC_APPID = "..." ; $env:VOLC_ACCESS_TOKEN = "..." # 走 volcengine

用法（需要 ADMIN，走 tools/run_as_admin.py 提权）：
    python tools/run_as_admin.py -- python repo/tools/add_asr_model.py --provider dashscope --apply
    python tools/run_as_admin.py -- python repo/tools/add_asr_model.py --provider volcengine --apply
不加 --apply 只打印将要创建的内容（key 会打码）。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

BASE = os.environ.get("NEXENT_BASE", "http://127.0.0.1:3300/api")
TMP = os.environ.get("TEMP", r"C:\Windows\Temp")


def mask(s: str) -> str:
    if not s:
        return "(空)"
    return s[:6] + "***" + s[-4:] if len(s) > 12 else "***"


def tok() -> str:
    return open(os.path.join(TMP, "nexent_tok.txt"), encoding="ascii").read().strip()


def call(path: str, data=None, method=None, timeout: int = 40):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
    req = urllib.request.Request(BASE + path, data=body, method=method or ("POST" if body else "GET"))
    t = tok()
    req.add_header("Authorization", "Bearer " + t)
    req.add_header("Cookie", "nexent_access_token=" + t)
    if body:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            return r.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"raw": raw[:400]}


PROVIDERS = {
    "dashscope": {
        "model_factory": "DashScope-STT",
        "model_name": "paraformer-realtime-v2",
        "display_name": "Paraformer实时语音识别",
        "base_url": "wss://dashscope.aliyuncs.com/api-ws/v1/realtime",
        "model_type": "stt",
        "needs": ("api_key",),
    },
    "volcengine": {
        "model_factory": "VolcEngine-STT",
        "model_name": "speech_istreaming",
        "display_name": "火山流式语音识别",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3/",
        "model_type": "stt",
        "needs": ("model_appid", "access_token"),
    },
}


def build(provider: str) -> dict:
    spec = dict(PROVIDERS[provider])
    needs = spec.pop("needs")
    payload = {
        "model_factory": spec["model_factory"],
        "model_name": spec["model_name"],
        "model_type": spec["model_type"],
        "display_name": spec["display_name"],
        "base_url": spec["base_url"],
        "ssl_verify": True,
        "skip_default_backfill": False,
    }
    missing: list[str] = []
    if provider == "dashscope":
        payload["api_key"] = os.environ.get("DASHSCOPE_API_KEY", "").strip()
        if not payload["api_key"]:
            missing = ["DASHSCOPE_API_KEY"]
    else:
        payload["model_appid"] = os.environ.get("VOLC_APPID", "").strip()
        payload["access_token"] = os.environ.get("VOLC_ACCESS_TOKEN", "").strip()
        if not payload["model_appid"]:
            missing.append("VOLC_APPID")
        if not payload["access_token"]:
            missing.append("VOLC_ACCESS_TOKEN")
    if missing:
        raise SystemExit(f"缺少凭据：{', '.join(missing)}（从环境变量传入，不要写进仓库）")
    return payload


def show(payload: dict) -> None:
    safe = dict(payload)
    for k in ("api_key", "access_token"):
        if safe.get(k):
            safe[k] = mask(safe[k])
    print(json.dumps(safe, ensure_ascii=False, indent=2))


def main(argv: list[str]) -> int:
    args = set(argv)
    apply = "--apply" in args
    provider = "dashscope"
    if "--provider" in argv:
        provider = argv[argv.index("--provider") + 1]
    model_override = argv[argv.index("--model-name") + 1] if "--model-name" in argv else None
    display_override = argv[argv.index("--display-name") + 1] if "--display-name" in argv else None
    delete_id = int(argv[argv.index("--delete") + 1]) if "--delete" in argv else None
    if provider not in PROVIDERS:
        raise SystemExit(f"--provider 只能是 {', '.join(PROVIDERS)}")

    if delete_id is not None:
        st, res = call("/model/delete", {"model_id": delete_id})
        print(f"[asr] delete #{delete_id} -> {st} {json.dumps(res, ensure_ascii=False)[:200]}")
        return 0 if st in (200, 204) else 1

    payload = build(provider)
    if model_override:
        payload["model_name"] = model_override
    if display_override:
        payload["display_name"] = display_override
    print(f"[asr] 将创建 {provider} / {payload['model_name']}（{payload['model_type']}）")
    show(payload)

    st, models = call("/model/list")
    rows = models if isinstance(models, list) else (models.get("data") or [])
    same = [m for m in rows if m.get("model_type") == "stt"]
    if same:
        print(f"[asr] 已有 {len(same)} 个 STT 模型：")
        for m in same:
            print("   ", m.get("model_id"), m.get("model_factory"), m.get("model_name"), "|", m.get("connect_status"))

    if not apply:
        print("[asr] 干跑：加 --apply 才会真正创建")
        return 0

    exists = [m for m in same if m.get("model_name") == payload["model_name"]]
    if exists:
        print(f"[asr] 已存在 #{exists[0].get('model_id')}，跳过创建")
    else:
        st, res = call("/model/create", payload)
        print(f"[asr] create -> {st} {json.dumps(res, ensure_ascii=False)[:400]}")
        if st not in (200, 201):
            return 1

    # healthcheck 的参数走 query 串，放 body 会 422
    from urllib.parse import quote
    q = f"?display_name={quote(payload['display_name'])}&model_type=stt"
    st, res = call("/model/healthcheck" + q, None, method="POST")
    print(f"[asr] healthcheck -> {st} {json.dumps(res, ensure_ascii=False)[:400]}")

    st, res = call("/model/backfill_defaults", {"display_names": [payload["display_name"]]})
    print(f"[asr] backfill_defaults -> {st} {json.dumps(res, ensure_ascii=False)[:300]}")

    st, models = call("/model/list")
    rows = models if isinstance(models, list) else (models.get("data") or [])
    for m in rows:
        if m.get("model_type") == "stt":
            print(f"[asr] 现在是：#{m.get('model_id')} {m.get('display_name')} | {m.get('connect_status')}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))