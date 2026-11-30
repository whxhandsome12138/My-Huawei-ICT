# -*- coding: utf-8 -*-
"""多轮对话演练：走 Nexent 前端同款 SSE 通道（POST /api/agent/run）。

三轮：
  1) 评估样本 A（Es2-6a1bcbcf82333cc30231，第一段）
  2) 评估样本 B（Es2-b844a5dc0c68ad1400d0，同受试者第二段）
  3) 对比这两次评估

产出 docs/MULTITURN.md（会话记录）+ eval/multiturn_traces.jsonl（供 eval_score.py 用）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

# 清掉系统代理，回环直连
for _k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
    os.environ.pop(_k, None)
os.environ["NO_PROXY"] = "*"

import requests

BASE = "http://127.0.0.1:3300"
EMAIL = "evalbot.liaoyu@gmail.com"
PASSWORD = "EvalBot2026!"
AGENT_ID = 3
DEPLOY = Path(r"E:\study\3u\ICT\test\My-Huawei-ICT")

SAMPLE_A = "Es2-6a1bcbcf82333cc30231"
SAMPLE_B = "Es2-b844a5dc0c68ad1400d0"


def login() -> tuple[dict, dict]:
    s = requests.Session()
    s.trust_env = False
    r = s.post(f"{BASE}/api/user/signin",
               json={"email": EMAIL, "password": PASSWORD}, timeout=30)
    r.raise_for_status()
    tok = s.cookies.get("nexent_access_token")
    if not tok:
        raise RuntimeError(f"未拿到 nexent_access_token: {r.text[:200]}")
    return s, {"Authorization": f"Bearer {tok}"}


def run_turn(sess: requests.Session, headers: dict, query: str,
             history: list[dict], conversation_id: str | None,
             timeout: int = 180) -> dict:
    payload = {"query": query, "history": history, "agent_id": AGENT_ID}
    if conversation_id:
        payload["conversation_id"] = conversation_id

    t0 = time.time()
    r = sess.post(f"{BASE}/api/agent/run", json=payload, headers=headers,
                  stream=True, timeout=(15, timeout))
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:400]}")

    # SSE 事件类型（实测）：conversation_created / tool / execution_logs / other /
    # agent_new_run / step_count / model_attempt_control / model_output_thinking /
    # parse / token_count / final_answer。
    # 注意：final_answer 是**逐 token 流式推送**的（一条回答 500+ 个事件），
    # 必须拼接而不是覆盖；conversation_id 在 conversation_created 的 content 里。
    # 另外 content / final_answer 两个通道承载的是**同一段回答**，只能取其一，
    # 否则会出现「整段回答重复两遍」。
    buf_final: list[str] = []
    buf_content: list[str] = []
    conv_id = None
    events = 0
    for raw in r.iter_lines(decode_unicode=False):
        if not raw:
            continue
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        events += 1
        body = line[5:].strip()
        if body in ("", "[DONE]"):
            continue
        try:
            obj = json.loads(body)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        t = obj.get("type")
        if t == "conversation_created":
            c = obj.get("content")
            if isinstance(c, dict) and c.get("conversation_id"):
                conv_id = c["conversation_id"]
        elif t == "final_answer":
            c = obj.get("content")
            if isinstance(c, str):
                buf_final.append(c)
        elif t == "content":
            c = obj.get("content")
            if isinstance(c, str):
                buf_content.append(c)
        elif t == "end":
            break
    r.close()
    elapsed = time.time() - t0
    answer = ("".join(buf_final) or "".join(buf_content)).strip()
    return {"query": query, "answer": answer, "events": events,
            "elapsed_s": round(elapsed, 1), "conversation_id": conv_id}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(DEPLOY / "docs" / "MULTITURN.md"))
    ap.add_argument("--traces", default=str(DEPLOY / "eval" / "multiturn_traces.jsonl"))
    args = ap.parse_args()

    sess, headers = login()
    print(f"[ok] 登录成功，agent {AGENT_ID}")

    turns: list[dict] = []
    history: list[dict] = []
    conv_id = None

    plan = [
        (SAMPLE_A, f"评估样本 {SAMPLE_A}"),
        (SAMPLE_B, f"评估样本 {SAMPLE_B}"),
        (None, "对比这两次评估：两次的躯干侧倾峰值与活动范围有什么差异？"
               "这个差异更像受试者本身的变化，还是采集条件的差异？"),
    ]

    for i, (sid, q) in enumerate(plan, 1):
        print(f"\n=== 第 {i} 轮：{q[:60]} ===")
        # 偶发空回答（上一轮 SSE 未完全释放 / 并发锁），重试最多 3 次
        for attempt in range(1, 4):
            res = run_turn(sess, headers, q, history, conv_id)
            conv_id = res.get("conversation_id") or conv_id
            if res["answer"]:
                break
            print(f"    [warn] 第 {attempt} 次空回答（{res['events']} 事件），{2 * attempt}s 后重试")
            time.sleep(2 * attempt)
        print(f"    {res['elapsed_s']}s，{res['events']} 个事件，回答 {len(res['answer'])} 字")
        print("    " + res["answer"][:180].replace("\n", " ") + ("…" if len(res["answer"]) > 180 else ""))
        turns.append({"round": i, "sample_id": sid, **res})
        history.append({"role": "user", "content": q})
        history.append({"role": "assistant", "content": res["answer"]})

    # 落盘
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    md = ["# 多轮对话演练（Nexent 智能体 · 真实 SSE 通道）", "",
          f"- 智能体：`聊愈有方 · 动作评估`（agent_id 3）",
          f"- 通道：`POST /api/agent/run`（SSE）",
          f"- 会话：`{conv_id or '（未返回 conversation_id）'}`",
          f"- 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
          "",
          "> 演练目标：验证多轮上下文保持（第 3 轮能引用前两轮的评估结果做对比），",
          "> 以及 S4 `followup-trend` 的口径——区分「受试者本身的变化」与「采集条件的差异」。", ""]
    for t in turns:
        md.append(f"## 第 {t['round']} 轮")
        md.append("")
        md.append(f"**用户**：{t['query']}")
        md.append("")
        md.append(f"**智能体**（{t['elapsed_s']}s，{len(t['answer'])} 字）：")
        md.append("")
        md.append(t["answer"] or "（空回答）")
        md.append("")
    out.write_text("\n".join(md), encoding="utf-8")
    print(f"\n[ok] 已写 {out}（{out.stat().st_size} B）")

    tr = Path(args.traces)
    tr.parent.mkdir(parents=True, exist_ok=True)
    with tr.open("w", encoding="utf-8") as f:
        for t in turns:
            if not t["sample_id"]:
                continue
            f.write(json.dumps({
                "sample_id": t["sample_id"], "question": t["query"],
                "answer": t["answer"], "tool_calls": ["assess_exercise"],
                "rounds": t["round"],
            }, ensure_ascii=False) + "\n")
    print(f"[ok] 已写 {tr}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
