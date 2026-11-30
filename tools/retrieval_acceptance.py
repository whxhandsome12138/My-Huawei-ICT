# -*- coding: utf-8 -*-
"""知识库检索验收：重排打开后，各问题的 top-3 命中、位置与分数。"""
from __future__ import annotations

import json
import os
import sys
import time

for _k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
    os.environ.pop(_k, None)
os.environ["NO_PROXY"] = "*"

import requests

BASE = "http://127.0.0.1:3300"
INDEX = "1-c2ddf4f406984294b2dcaf41137919d2"

QUERIES = [
    ("Q1", "torso_tilt_left_range 37.489 是怎么算出来的？", "DEVIATION.md"),
    ("Q2", "374 个有效组合是怎么变成 371 的？", "COHORT_67_1.md"),
    ("Q3", "样本编号不存在时应该怎么回答？", "ERROR_CODES.md"),
    ("Q4", "重复次数怎么判断是否达标？", "LABELS_AND_REFERENCE.md"),
    ("Q5", "质量位 partial 的样本能不能出结论？", "LABELS_AND_REFERENCE.md"),
    ("Q6", "参照中位数是几个人算出来的，能不能叫临床常模？", "LABELS_AND_REFERENCE.md"),
    ("Q7", "回放数据的来源是什么，会不会被当成实时数据？", "DEPLOYMENT.md"),
]


def main() -> int:
    s = requests.Session()
    s.trust_env = False
    r = s.post(f"{BASE}/api/user/signin",
               json={"email": "evalbot.liaoyu@gmail.com", "password": "EvalBot2026!"}, timeout=30)
    if r.status_code != 200:
        print(f"[err] signin {r.status_code} {r.text[:200]}")
        return 1
    h = {"Authorization": f"Bearer {s.cookies.get('nexent_access_token')}",
         "Content-Type": "application/json"}

    out, hits, firsts, lats = [], 0, 0, []
    for tag, q, expect in QUERIES:
        t0 = time.time()
        r = s.post(f"{BASE}/api/indices/search/hybrid", headers=h,
                   json={"query": q, "index_names": [INDEX], "top_k": 3}, timeout=120)
        ms = int((time.time() - t0) * 1000)
        lats.append(ms)
        results = (r.json().get("results") or []) if r.status_code == 200 else []
        files = [it.get("filename") or "?" for it in results]
        rank = next((i + 1 for i, f in enumerate(files) if f == expect), None)
        hits += 1 if rank else 0
        firsts += 1 if rank == 1 else 0
        print(f"\n{tag} [{r.status_code} {ms}ms] {q}")
        print(f"    期望 {expect}  →  命中排位 {rank or '未命中'}")
        for i, it in enumerate(results, 1):
            sd = it.get("score_details") or {}
            print(f"      {i}. {it.get('filename','?'):26} score={round(float(it.get('score') or 0), 4):<7} "
                  f"accurate={sd.get('accurate')} semantic={sd.get('semantic')}")
        out.append({"tag": tag, "query": q, "expect": expect, "rank": rank,
                    "elapsed_ms": ms, "top3": [
                        {"rank": i, "filename": it.get("filename"), "score": it.get("score"),
                         "score_details": it.get("score_details"),
                         "head": (it.get("content") or "")[:160]}
                        for i, it in enumerate(results, 1)]})
        time.sleep(0.5)

    print(f"\n{'='*64}")
    print(f"top-3 命中 {hits}/{len(QUERIES)}   top-1 命中 {firsts}/{len(QUERIES)}   "
          f"延迟 min/median/max = {min(lats)}/{sorted(lats)[len(lats)//2]}/{max(lats)} ms")

    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "retrieval_acceptance.json")
    with open(p, "w", encoding="utf-8") as fh:
        json.dump({"index": INDEX, "top_k": 3, "hits": hits, "firsts": firsts,
                   "latency_ms": lats, "queries": out}, fh, ensure_ascii=False, indent=2)
    print(f"[ok] -> {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
