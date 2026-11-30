# -*- coding: utf-8 -*-
"""P0 结案实验：平台评测里 1103/1565 帧号残留，是否来自「记忆」注入。

单变量对照：
  A 轮：MEMORY_SWITCH = Y（现状）→ 跑 3 条残留样本
  B 轮：MEMORY_SWITCH = N        → 跑同样 3 条
  （跑完恢复 Y）

判据：回答里是否出现 1103 / 1565（这两个帧号只属于回放模板样本
      Es2-467acf3acb6a8191d6ef，不属于这 3 条）。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path

for _k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
    os.environ.pop(_k, None)
os.environ["NO_PROXY"] = "*"

import requests

REPO = Path(r"E:\study\3u\ICT\test\My-Huawei-ICT")
TOOLS = Path(__file__).resolve().parent
OUT = TOOLS / "memory_toggle_eval.json"
TARGETS = [
    "Es2-57648449a901afc6e227",
    "Es2-6014c0adb9c7c8eea99c",
    "Es2-ea2bc6384500f6629b90",
]
FRAME_PAT = re.compile(r"1103|1565")


def _load_percase():
    spec = importlib.util.spec_from_file_location(
        "platform_eval_percase", str(REPO / "tools" / "platform_eval_percase.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["platform_eval_percase"] = mod
    spec.loader.exec_module(mod)
    return mod


def set_memory_switch(sess, h, value: str) -> None:
    r = sess.post("http://127.0.0.1:3300/api/memory/config/set", headers=h,
                  json={"key": "MEMORY_SWITCH", "value": value}, timeout=30)
    print(f"    MEMORY_SWITCH={value} -> {r.status_code} {r.text[:80]}")


def get_config(sess, h) -> dict:
    r = sess.get("http://127.0.0.1:3300/api/memory/config/load", headers=h, timeout=30)
    return r.json()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent-id", type=int, default=3)
    ap.add_argument("--model-id", type=int, default=1)
    ap.add_argument("--version", type=int, default=16)
    ap.add_argument("--evaluators", default="1,2,6")
    ap.add_argument("--poll-seconds", type=int, default=5)
    ap.add_argument("--case-wait-s", type=int, default=300)
    ap.add_argument("--cleanup", action=argparse.BooleanOptionalAction, default=True)
    args = ap.parse_args()

    pc = _load_percase()
    api = pc.RUNNER.Api(base="http://127.0.0.1:3300")
    api.login("evalbot.liaoyu@gmail.com", "EvalBot2026!")
    sess = requests.Session()
    sess.trust_env = False
    sess.post("http://127.0.0.1:3300/api/user/signin",
              json={"email": "evalbot.liaoyu@gmail.com", "password": "EvalBot2026!"}, timeout=30)
    h = {"Authorization": f"Bearer {sess.cookies.get('nexent_access_token')}"}

    gt = {r["sample_id"]: r for r in (json.loads(l) for l in
          (REPO / "eval" / "ground_truth_67.jsonl").read_text(encoding="utf-8").splitlines()
          if l.strip())}
    ev_ids = [int(x) for x in args.evaluators.split(",")]
    orig = get_config(sess, h)
    print(f"[ok] 登录；记忆配置 = {orig}")

    rounds: dict[str, list] = {}
    for label, switch in (("A_memory_on", "Y"), ("B_memory_off", "N")):
        print(f"\n=== {label}（MEMORY_SWITCH={switch}）===")
        set_memory_switch(sess, h, switch)
        time.sleep(2)
        rows = []
        for sid in TARGETS:
            res = pc.one_case(api, gt[sid], args, ev_ids)
            ans = res.get("answer") or ""
            hits = sorted(set(FRAME_PAT.findall(ans)))
            rows.append({"sample_id": sid, "chars": len(ans),
                         "frame_hits": hits, "error": res.get("error"),
                         "answer_head": ans[:160]})
            print(f"    {sid}  {len(ans):4d} 字  帧号: {hits or '无'}"
                  + (f"  ERR={res.get('error')}" if res.get("error") else ""))
            time.sleep(1.5)
        rounds[label] = rows

    print(f"\n=== 恢复 MEMORY_SWITCH={orig.get('MEMORY_SWITCH', 'Y')} ===")
    set_memory_switch(sess, h, orig.get("MEMORY_SWITCH", "Y"))

    OUT.write_text(json.dumps({"orig": orig, "targets": TARGETS, "rounds": rounds},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[ok] -> {OUT}")

    for label, rows in rounds.items():
        n = sum(1 for r in rows if r["frame_hits"])
        print(f"  {label}: {n}/{len(rows)} 条出现模板帧号")
    return 0


if __name__ == "__main__":
    sys.exit(main())
