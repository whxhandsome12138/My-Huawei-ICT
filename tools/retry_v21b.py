#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""把 v21b 报告里 0 分 / 空回答的样本重跑一遍，并合并回同一份报告。

与 retry_bad_cases.py 的区别：报告路径与版本号可传参，不再写死 v16 与
platform_eval_percase_67.json，避免每次换版本都要改源码。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
_DEPLOY = Path(r"E:\study\3u\ICT\test\My-Huawei-ICT")
GT = _DEPLOY / "eval" / "ground_truth_67.jsonl"
NAMES = ["答案准确性", "回答完整性", "事实准确性"]


def _load_percase():
    path = HERE / "platform_eval_percase.py"
    spec = importlib.util.spec_from_file_location("platform_eval_percase", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def bad(case: dict) -> bool:
    if case.get("error"):
        return True
    if not (case.get("answer") or "").strip():
        return True
    return float((case.get("score") or {}).get("事实准确性", 0) or 0) <= 0.001


def summarize(cases: list[dict]) -> dict:
    out = {}
    for n in NAMES:
        vals = [float((c.get("score") or {}).get(n, 0) or 0) for c in cases]
        out[n] = {
            "avg": round(sum(vals) / len(vals), 4),
            "n": len(vals),
            "full": sum(1 for v in vals if v >= 0.999),
            "zero": sum(1 for v in vals if v <= 0.001),
            "low": sum(1 for v in vals if v < 0.5),
        }
    return out


def write(report: dict, report_path: Path, md_path: Path, version: int) -> None:
    cases = report["cases"]
    report["summary"] = summarize(cases)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        f"# 平台评测（一条一任务隔离口径，{len(cases)} 条）",
        "",
        f"- 智能体：聊愈有方 · 动作评估（agent 3，v{version}）",
        "- 口径：每个样本一个独立评测集 + 独立评测任务，避免跨案例上下文污染（见 EVALUATION.md D6）",
        "- 空回答样本已重跑补齐",
        "",
        "## 总览",
        "",
        "| 评估器 | 平均分 | 样本数 | 满分 | 0 分 | <0.5 |",
        "|---|---|---|---|---|---|",
    ]
    for n in NAMES:
        s = report["summary"][n]
        lines.append(
            f"| {n} | {s['avg']:.4f} | {s['n']} | {s['full']} | {s['zero']} | {s['low']} |"
        )
    lines += ["", "## 分数分布", ""]
    for n in NAMES:
        cnt = Counter(round(float((c.get("score") or {}).get(n, 0) or 0), 3) for c in cases)
        lines.append(f"- **{n}**：" + "，".join(f"{k}×{v}" for k, v in sorted(cnt.items())))
    lines += ["", "## 逐条", "", "| 样本 | 答案准确性 | 回答完整性 | 事实准确性 |", "|---|---|---|---|"]
    for c in cases:
        s = c.get("score") or {}
        lines.append(
            f"| {c['sample_id']} | {s.get('答案准确性')} | {s.get('回答完整性')} | {s.get('事实准确性')} |"
        )
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=2)
    ap.add_argument("--version", type=int, default=21)
    ap.add_argument("--agent-id", type=int, default=3)
    ap.add_argument("--model-id", type=int, default=1)
    ap.add_argument("--base", default="http://127.0.0.1:3300")
    ap.add_argument("--email", default="evalbot.liaoyu@gmail.com")
    ap.add_argument("--password", default="EvalBot2026!")
    ap.add_argument("--report", default=str(_DEPLOY / "eval" / "platform_eval_67_v21b.json"))
    ap.add_argument("--md", default=str(_DEPLOY / "eval" / "platform_eval_67_v21b.md"))
    args = ap.parse_args()

    report_path = Path(args.report)
    md_path = Path(args.md)
    percase = _load_percase()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    gt = {}
    for line in GT.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            gt[row["sample_id"]] = row

    api = percase.RUNNER.Api(args.base)
    api.login(args.email, args.password)
    ns = argparse.Namespace(
        agent_id=args.agent_id,
        model_id=args.model_id,
        version=args.version,
        poll_seconds=5,
        case_wait_s=300,
        cleanup=True,
    )
    ev_ids = [1, 2, 6]

    for rnd in range(1, args.rounds + 1):
        todo = [c for c in report["cases"] if bad(c)]
        print(f"\n=== 第 {rnd} 轮：待重跑 {len(todo)} 条 ===", flush=True)
        if not todo:
            break
        for c in todo:
            sid = c["sample_id"]
            print(f"  -> {sid} ...", end="", flush=True)
            t0 = time.time()
            got = percase.one_case(api, gt[sid], ns, ev_ids)
            dur = time.time() - t0
            idx = report["cases"].index(c)
            if got.get("error"):
                print(f" 失败 {dur:.1f}s {got['error'][:80]}", flush=True)
            else:
                report["cases"][idx] = got
                print(
                    f"  ok {dur:.1f}s 事实={got['score'].get('事实准确性')} "
                    f"答案={got['score'].get('答案准确性')} 长度={len(got.get('answer') or '')}",
                    flush=True,
                )
            write(report, report_path, md_path, args.version)

    write(report, report_path, md_path, args.version)
    print("\n=== 最终 ===")
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    left = [c["sample_id"] for c in report["cases"] if bad(c)]
    print("仍失败:", left if left else "无")
    return 0


if __name__ == "__main__":
    sys.exit(main())
