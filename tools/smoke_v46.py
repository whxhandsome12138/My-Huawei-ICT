# -*- coding: utf-8 -*-
"""v46 冒烟测试：跑几条真实样本，确认三件事都生效。

检查点：
  A. 第二层兜底：回答里出现 17 项读数表（治疗师口吻的提问）
  B. 居家口吻不塞表格
  C. 护栏不误拦：回答正常返回，没有被 block 成空/降级

用法：
    python tools/smoke_v46.py
"""
from __future__ import annotations

import json
import os
import re
import sys
import time

for _k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
    os.environ.pop(_k, None)
os.environ["NO_PROXY"] = "*"

import requests

BASE = "http://127.0.0.1:3300"
EMAIL = "evalbot.liaoyu@gmail.com"
PASSWORD = "EvalBot2026!"
AGENT_ID = 3

# (样本, 提问, 期望口吻)
PLAN = [
    ("Es2-467acf3acb6a8191d6ef",
     "评估样本 Es2-467acf3acb6a8191d6ef，我要复核这条记录，请把 17 项读数都给我。", "clinician"),
    ("Es2-fbab3ba3e46a4ea94233",
     "评估样本 Es2-fbab3ba3e46a4ea94233，我这段练得怎么样？我看不懂那些数。", "layperson"),
    ("Es2-d6601ed0b6694ec63a28",
     "评估样本 Es2-d6601ed0b6694ec63a28", "neutral"),
]

# 17 项特征的中文名片段，用来数读数表覆盖了几项
FEATURE_HINTS = [
    "左侧躯干", "右侧躯干", "左肘", "右肘", "左膝", "右膝",
    "双肩", "双手", "双髋", "左侧躯干上向", "左侧躯干下向",
    "右侧躯干上向", "右侧躯干下向", "活动范围",
]


def login():
    s = requests.Session()
    s.trust_env = False
    r = s.post(f"{BASE}/api/user/signin",
               json={"email": EMAIL, "password": PASSWORD}, timeout=30)
    r.raise_for_status()
    tok = s.cookies.get("nexent_access_token")
    return s, {"Authorization": f"Bearer {tok}"}


def run_turn(sess, headers, query, timeout=240):
    payload = {"query": query, "history": [], "agent_id": AGENT_ID}
    t0 = time.time()
    r = sess.post(f"{BASE}/api/agent/run", json=payload, headers=headers,
                  stream=True, timeout=(15, timeout))
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
    # 按 attempt_id 分组收集：人在回路开启后，自检不通过会重新生成最终答案，
    # 两个 attempt 的 delta 都走 final_answer 通道。直接拼接会出现「回答重复两遍」，
    # 这是客户端拼接的问题，不是智能体真的答了两遍——UI 只展示最后一个 attempt。
    by_attempt = {}
    order = []
    buf_content, buf_err = [], []
    events = 0
    for raw in r.iter_lines(decode_unicode=False):
        if not raw:
            continue
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        body = line[5:].strip()
        if body in ("", "[DONE]"):
            continue
        events += 1
        try:
            obj = json.loads(body)
        except Exception:
            continue
        t = obj.get("type")
        if t == "final_answer":
            c = obj.get("content")
            if isinstance(c, str):
                aid = obj.get("attempt_id") or "(none)"
                if aid not in by_attempt:
                    by_attempt[aid] = []
                    order.append(aid)
                by_attempt[aid].append(c)
        elif t == "content":
            c = obj.get("content")
            if isinstance(c, str):
                buf_content.append(c)
        elif t in ("error", "exception"):
            buf_err.append(str(obj)[:300])
        elif t == "end":
            break
    r.close()

    # 取最后一个「有内容」的 attempt：自检失败重生成时，最后一版才是最终展示的
    answer = ""
    used_attempt = None
    for aid in reversed(order):
        txt = "".join(by_attempt[aid]).strip()
        if txt:
            answer, used_attempt = txt, aid
            break
    if not answer:
        answer = "".join(buf_content).strip()
    return {
        "answer": answer,
        "events": events,
        "attempts": len(order),
        "used_attempt": used_attempt,
        "elapsed_s": round(time.time() - t0, 1),
        "errors": buf_err,
    }


def analyse(answer: str, persona: str):
    n_rows = answer.count("|") // 4          # 粗略：表格行数
    has_table = "|---" in answer or "| :--" in answer
    hinted = sum(1 for h in FEATURE_HINTS if h in answer)
    print(f"    表格: {has_table}   覆盖特征关键词: {hinted}/{len(FEATURE_HINTS)}"
          f"   竖线数: {answer.count('|')}")
    return {"has_table": has_table, "hinted": hinted, "n_rows": n_rows}


def main() -> int:
    sess, headers = login()
    print(f"[ok] 登录成功，agent {AGENT_ID}")
    results = []
    for sid, q, persona in PLAN:
        print(f"\n=== {persona}  {sid} ===")
        res = run_turn(sess, headers, q)
        a = res["answer"]
        print(f"    {res['elapsed_s']}s  {res['events']} 事件  回答 {len(a)} 字")
        if res["errors"]:
            print(f"    [error] {res['errors'][:2]}")
        if not a:
            print("    [FAIL] 空回答")
            results.append({"sample_id": sid, "persona": persona, "ok": False})
            continue
        m = analyse(a, persona)
        head = a[:200].replace("\n", " ")
        print(f"    开头: {head}…")
        results.append({"sample_id": sid, "persona": persona, "ok": True,
                        "len": len(a), **m, "answer": a})

    out = os.path.join(os.path.dirname(__file__), "..", "eval", "smoke_v46.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)
    print(f"\n[ok] 明细 -> {os.path.abspath(out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
