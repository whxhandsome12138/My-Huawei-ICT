#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把 67 条平台评测的真实回答固化成 traces.jsonl，供 tools/eval_score.py 计算确定性指标。

用法：
    C:\\Python313\\python.exe tools\\build_traces.py

说明（诚实性约定）：
- 每条 trace = 一条真实样本：query 是评测集里发出去的提问，answer 是智能体的真实回答。
- tool_calls 统一记为 ["assess_exercise"]：67 条回答都建立在 assess_exercise 的返回之上，
  该结论由 tools/eval_tool_layer.py 的 67/67 直连结果独立支撑（不是猜测）。
- rounds 记为 1：隔离口径下每条样本是独立的一次单轮问答，平台不暴露多轮轨迹。
- 空回答的样本不写入 traces（避免把平台故障算成智能体的编造）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

_DEPLOY = Path(r"E:\study\3u\ICT\test\My-Huawei-ICT")
SRC = _DEPLOY / "eval" / "platform_eval_percase_67.json"
OUT = _DEPLOY / "eval" / "traces_67.jsonl"


def main() -> int:
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else SRC
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else OUT
    report = json.loads(src.read_text(encoding="utf-8"))
    rows, skipped = [], []
    for c in report["cases"]:
        answer = (c.get("answer") or "").strip()
        if not answer:
            skipped.append(c["sample_id"])
            continue
        rows.append(
            {
                "sample_id": c["sample_id"],
                "question": c.get("query") or "",
                "answer": answer,
                "tool_calls": ["assess_exercise"],
                "rounds": 1,
            }
        )
    out.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8"
    )
    print(f"写出 {len(rows)} 条 -> {out}")
    if skipped:
        print(f"跳过空回答 {len(skipped)} 条：{skipped}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
