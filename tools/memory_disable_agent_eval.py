# -*- coding: utf-8 -*-
"""P0 结案实验二：彻底禁用该智能体的记忆（disable_agent），看 1103/1565 是否消失。

对照：
  C 轮：MEMORY_SWITCH=Y + disable_agent(3)   → 3 条
  D 轮：恢复（重新启用记忆）                  → 3 条
每次保存**完整回答**，并用正则定位 1103/1565 的上下文。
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
OUT = TOOLS / "memory_disable_agent_eval.json"
TARGETS = [
    "Es2-57648449a901afc6e227",
    "Es2-6014c0adb9c7c8eea99c",
    "Es2-ea2bc6384500f6629b90",
]
FRAME_PAT = re.compile(r"(?<!\d)(1103|1565)(?!\d)")
BASE = "http://127.0.0.1:3300"


def _load_percase():
    spec = importlib.util.spec_from_file_location(
        "platform_eval_percase", str(REPO / "tools" / "platform_eval_percase.py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules["platform_eval_percase"] = mod
    spec.loader.exec_module(mod)
    return mod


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
    api = pc.RUNNER.Api(base=BASE)
    api.login("evalbot.liaoyu@gmail.com", "EvalBot2026!")
    sess = requests.Session()
    sess.trust_env = False
    sess.post(f"{BASE}/api/user/signin",
              json={"email": "evalbot.liaoyu@gmail.com", "password": "EvalBot2026!"}, timeout=30)
    h = {"Authorization": f"Bearer {sess.cookies.get('nexent_access_token')}"}

    gt = {r["sample_id"]: r for r in (json.loads(l) for l in
          (REPO / "eval" / "ground_truth_67.jsonl").read_text(encoding="utf-8").splitlines()
          if l.strip())}
    ev_ids = [int(x) for x in args.evaluators.split(",")]

    def run_round(label: str) -> list:
        print(f"\n=== {label} ===")
        rows = []
        for sid in TARGETS:
            res = pc.one_case(api, gt[sid], args, ev_ids)
            ans = res.get("answer") or ""
            hits = sorted(set(FRAME_PAT.findall(ans)))
            rows.append({"sample_id": sid, "chars": len(ans), "frame_hits": hits,
                         "error": res.get("error"), "answer": ans})
            print(f"    {sid}  {len(ans):4d} 字  帧号: {hits or '无'}"
                  + (f"  ERR={res.get('error')}" if res.get("error") else ""))
            time.sleep(1.5)
        return rows

    r = sess.post(f"{BASE}/api/memory/config/disable_agent", headers=h,
                  json={"agent_id": str(args.agent_id)}, timeout=30)
    print(f"[disable_agent({args.agent_id})] -> {r.status_code} {r.text[:120]}")
    time.sleep(2)
    c_rows = run_round("C_disable_agent")

    r = sess.delete(f"{BASE}/api/memory/config/disable_agent/{args.agent_id}",
                    headers=h, timeout=30)
    print(f"[re-enable] DELETE -> {r.status_code} {r.text[:120]}")
    time.sleep(2)
    d_rows = run_round("D_memory_restored")

    OUT.write_text(json.dumps({"targets": TARGETS,
                               "rounds": {"C_disable_agent": c_rows, "D_memory_restored": d_rows}},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n[ok] -> {OUT}")
    for label, rows in (("C_disable_agent", c_rows), ("D_memory_restored", d_rows)):
        n = sum(1 for r in rows if r["frame_hits"])
        print(f"  {label}: {n}/{len(rows)} 条出现模板帧号")
    return 0


if __name__ == "__main__":
    sys.exit(main())
