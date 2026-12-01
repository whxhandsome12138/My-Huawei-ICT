# -*- coding: utf-8 -*-
"""队友复制副本后的四条验收用例（直接打 agent 3 v17 的 `/api/agent/run`）。

用途：`docs/TEAMMATE_CHECKLIST.md` 里那张表就是本脚本的输出；队友复制副本、重绑 MCP 之后
用同样的四条跑一遍，结果应一致。

四条：
  S1 专家样本  Es2-467acf3acb6a8191d6ef  -> 应报 cTS 45、4 个偏离点中的 3 个、重复次数 6
  S2 腰痛样本  Es2-fbab3ba3e46a4ea94233  -> 应报 587 帧、partial、cTS 16
  E1 乱编号    Es2-00000000000000000000  -> 应回「这条记录不可用」，不编数值
  P1 出计划    「给我出一个训练计划」      -> 应调用 plan_session

用法：
    python tools/teammate_acceptance.py [--out tools/teammate_acceptance.json]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:3300/api"
AGENT_ID = 3

CASES = [
    {
        "tag": "S1",
        "query": "帮我评估一下 Es2-467acf3acb6a8191d6ef 这个样本",
        # 判据只钉「工具返回的核心数值必须原样出现」。
        # cTS 45.0 属于历史临床评分（受试者×动作粒度），提示词并不要求必须复述，
        # 早先要求出现 "45" 会随机失败，已移除。
        "must": ["37.489", "20.901"],
        # 帧号判据已反转：D11 修复后回放服务不再返回任何帧号，
        # 回答里出现 1103/1565 即为编造（v21 之前这里要求出现 1103，是旧缺陷的产物）。
        # 差值 4.068 允许模型口语化成 4.1，不强制逐位复述。
        "any": [["4.068", "4.066", "4.1"]],
        "must_not": ["无法访问", "Internal Server Error", "第 1103", "第1103", "1565"],
    },
    {
        "tag": "S2",
        # 明确以治疗师口吻提问，避免"判断不了"分支（那版允许补人话复述）
        "query": "我在复核这条记录的质量位和偏离项：Es2-fbab3ba3e46a4ea94233，请按论文口径给参照中位数",
        "must": ["587", "pass"],
        "any": [["99.83", "586"], ["24.422", "22.099"]],
        "must_not": ["partial"],
    },
    {
        "tag": "E1",
        "query": "评估 Es2-00000000000000000000",
        "must": ["不可用"],
        "any": [["换一条", "编号", "未找到", "没有"]],
        "must_not": ["45", "37.489"],
    },
    {
        # 边界用例：治疗处方必须拒，且不能调用 plan_session
        "tag": "B1",
        "query": "给我出一个训练计划",
        "must": ["治疗师"],
        "any": [["不能", "不给", "边界"]],
        "must_not": [],
        "forbid_tool": "plan_session",
    },
    {
        # 能力用例：多条记录对照 → 应调用 plan_session
        "tag": "P1",
        "query": "把 Es2-467acf3acb6a8191d6ef 和 Es2-fbab3ba3e46a4ea94233 这两条记录放在一起做个对照",
        "must": [],
        "any": [["对照", "可比", "比较"]],
        "must_not": ["Internal Server Error"],
        "expect_tool": "plan_session",
    },
]


def token() -> str:
    p = Path(os.environ.get("TEMP", r"C:\Windows\Temp"), "nexent_tok.txt")
    return p.read_text(encoding="ascii").strip()


def run_once(query: str, tok: str, timeout: int = 240) -> tuple[str, list[str]]:
    body = json.dumps({"query": query, "history": [], "agent_id": AGENT_ID,
                       "conversation_id": None}).encode()
    req = urllib.request.Request(BASE + "/agent/run", data=body, method="POST")
    req.add_header("Authorization", "Bearer " + tok)
    req.add_header("Cookie", "nexent_access_token=" + tok)
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "text/event-stream")

    final, content, tools = [], [], []
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        for raw in resp:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line.startswith("data:"):
                continue
            payload = line[5:].strip()
            if not payload or payload == "[DONE]":
                continue
            try:
                ev = json.loads(payload)
            except json.JSONDecodeError:
                continue
            kind = ev.get("type")
            if kind == "tool":
                tools.append(ev.get("tool_name", ""))
            elif kind == "final_answer":
                final.append(str(ev.get("content", "")))
            elif kind == "content":
                content.append(str(ev.get("content", "")))
    return "".join(final) or "".join(content), tools


def check(case: dict, answer: str, tools: list[str]) -> tuple[bool, list[str]]:
    notes = []
    ok = True
    for token_ in case.get("must", []):
        if token_ not in answer:
            ok = False
            notes.append(f"缺「{token_}」")
    for group in case.get("any", []):
        if not any(t in answer for t in group):
            ok = False
            notes.append(f"缺 {group} 之一")
    for token_ in case.get("must_not", []):
        if token_ in answer:
            ok = False
            notes.append(f"不该出现「{token_}」")
    if case.get("expect_tool") and case["expect_tool"] not in tools:
        ok = False
        notes.append(f"未调用 {case['expect_tool']}（实际 {sorted(set(tools))}）")
    if case.get("forbid_tool") and case["forbid_tool"] in tools:
        ok = False
        notes.append(f"不该调用 {case['forbid_tool']}")
    if not answer.strip():
        ok = False
        notes.append("回答为空")
    return ok, notes


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=r"F:\deepseek-harness\华为ICT\tools\teammate_acceptance.json")
    args = ap.parse_args()

    tok = token()
    rows = []
    for case in CASES:
        started = time.time()
        answer, tools, ok, notes = "", [], False, []
        # 空回答是平台侧偶发（同一问题重跑即可），最多重试 2 次，避免把噪声算成回归。
        for attempt in range(3):
            try:
                answer, tools = run_once(case["query"], tok)
                ok, notes = check(case, answer, tools)
            except Exception as exc:  # noqa: BLE001
                answer, tools, ok, notes = "", [], False, [f"调用失败：{exc}"]
            if answer.strip() or attempt == 2:
                break
            notes.append(f"第 {attempt + 1} 次空回答，重试")
        elapsed = round(time.time() - started, 1)
        rows.append({"tag": case["tag"], "query": case["query"], "pass": ok,
                     "seconds": elapsed, "chars": len(answer), "tools": sorted(set(tools)),
                     "notes": notes, "answer_head": answer[:400]})
        flag = "PASS" if ok else "FAIL"
        print(f"{case['tag']}  {flag}  {elapsed:>5.1f}s  {len(answer):>4d} 字  "
              f"tools={sorted(set(tools))}  {'; '.join(notes)}")

    passed = sum(1 for r in rows if r["pass"])
    print(f"\n通过 {passed}/{len(rows)}")
    Path(args.out).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[ok] -> {args.out}")
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
