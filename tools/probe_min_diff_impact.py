# -*- coding: utf-8 -*-
"""量化 c-0001「最小可报告差异 1.0°」如果生效，会动多少东西。

结论用于判断：这条修正条目该不该进 v1.1，以及「可进化测试」的断言该怎么写。
"""
from __future__ import annotations

import io
import json
from pathlib import Path

GT = Path(__file__).resolve().parent.parent / "eval" / "ground_truth_67.jsonl"


def main() -> int:
    rows = [json.loads(l) for l in io.open(GT, encoding="utf-8") if l.strip()]
    total_feat = 0
    total_below = 0
    emptied = []          # 阈值 1.0 后一条偏离都不剩的样本
    per_sample = []

    for r in rows:
        devs = r["deviations"]
        total_feat += len(devs)
        below = [d for d in devs if abs(float(d["difference"])) < 1.0]
        kept = [d for d in devs if abs(float(d["difference"])) >= 1.0]
        total_below += len(below)
        if devs and not kept:
            emptied.append(r["sample_id"])
        per_sample.append((r["sample_id"], len(devs), len(kept)))

    print(f"样本数            : {len(rows)}")
    print(f"特征级偏离点总数  : {total_feat}")
    print(f"|diff| < 1.0 的   : {total_below}  ({total_below/total_feat:.1%})")
    print(f"阈值生效后剩      : {total_feat - total_below}")
    print()
    print(f"原本有偏离、阈值后归零的样本 : {len(emptied)}")
    for s in emptied:
        print(f"  {s}")
    print()
    print("偏离点数量变化最大的 5 条：")
    per_sample.sort(key=lambda x: (x[1] - x[2]), reverse=True)
    for sid, before, after in per_sample[:5]:
        print(f"  {sid}  {before} -> {after}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
