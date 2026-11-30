# -*- coding: utf-8 -*-
"""智能体侧检索验收：走 /api/agent/run 的 SSE，抓 search_content 事件里的
召回文件名与分数，判断「重排是否在智能体链路里生效」。
"""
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
AGENT_ID = 3
QUERIES = [
    ("A1", "torso_tilt_left_range 37.489 是怎么算出来的？", "DEVIATION"),
    ("A2", "重复次数怎么判断是否达标？", "LABELS"),
    ("A3", "质量位 partial 的样本能不能出结论？", "LABELS"),
]


def run_one(s, h, q, timeout=180):
    payload = {"query": q, "history": [], "agent_id": AGENT_ID, "conversation_id": None}
    t0 = time.time()
    with s.post(f"{BASE}/api/agent/run", headers=h, json=payload,
                stream=True, timeout=timeout) as r:
        buf, events = "", []
        for raw in r.iter_lines(decode_unicode=True):
            if raw is None:
                continue
            line = raw.strip()
            if not line.startswith("data:"):
                continue
            chunk = line[5:].strip()
            if not chunk or chunk == "[DONE]":
                continue
            try:
                events.append(json.loads(chunk))
            except json.JSONDecodeError:
                pass
            if time.time() - t0 > timeout:
                break
    return events, time.time() - t0


def main() -> int:
    s = requests.Session()
    s.trust_env = False
    r = s.post(f"{BASE}/api/user/signin",
               json={"email": "evalbot.liaoyu@gmail.com", "password": "EvalBot2026!"}, timeout=30)
    h = {"Authorization": f"Bearer {s.cookies.get('nexent_access_token')}",
         "Content-Type": "application/json", "Accept": "text/event-stream"}

    out = []
    for tag, q, expect in QUERIES:
        events, secs = run_one(s, h, q)
        kinds = {}
        for e in events:
            kinds[e.get("type")] = kinds.get(e.get("type"), 0) + 1
        search = [e for e in events if e.get("type") == "search_content"]
        answer = "".join(e.get("content") or "" for e in events if e.get("type") == "final_answer")
        print(f"\n=== {tag} {q}  [{secs:.1f}s, {len(events)} 事件] 期望含「{expect}」 ===")
        print(f"    事件类型: {kinds}")
        print(f"    search_content: {len(search)} 条；回答 {len(answer)} 字；"
              f"提及期望文档: {expect in answer}")
        for e in search[:4]:
            txt = (e.get("content") or "")[:80].replace("\n", " ")
            print(f"      召回: {txt}")
        out.append({"tag": tag, "query": q, "expect": expect, "seconds": round(secs, 1),
                    "event_kinds": kinds, "search_hits": len(search),
                    "answer_chars": len(answer), "mentions_expect": expect in answer,
                    "answer_head": answer[:200]})
        time.sleep(2)

    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent_retrieval_acceptance.json")
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    print(f"\n[ok] -> {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
