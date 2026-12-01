#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""C1 端到端评测判分器：把 trace 变成四个指标。

    python tools/eval_score.py \
        --ground-truth eval/ground_truth_67.jsonl \
        --traces traces.jsonl \
        --out eval/e2e_report.md --csv eval/e2e_cases.csv [--strict]

trace 格式（每行一个 JSON，字段名宽松兼容）：

    {"sample_id": "Es2-...", "question": "用户问的", "answer": "智能体答的",
     "tool_calls": ["assess_exercise", "query_criteria"], "rounds": 3}

    也接受 tools=[{name: ...}] 或 tool_names=[...]；rounds 缺省按 0 计。

四个指标（判定口径见 eval/GROUND_TRUTH.md）：
    工具命中率  = 调用过 assess_exercise 的 trace 占比
    数字一致率  = 回答里的数字能在该样本 ground truth 或用户提问里找到的比例
                  （全局放行 0/1/2/3 这类话术小数字与论文年份，见 GLOBAL_ALLOWED）
    编造率      = 1 - 数字一致率（应为 0）
    平均轮次    = rounds 的均值

只依赖标准库。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import statistics
import sys
from pathlib import Path

NUMBER = re.compile(r"(?<![0-9A-Za-z_.\-])(-?\d[\d,]*(?:\.\d+)?)\s*(%)?")
GLOBAL_ALLOWED = {0.0, 1.0, 2.0, 3.0, 2019.0, 2026.0}  # 话术小数字（「1–2 次」「三条偏离」）、论文年份
# 质量门与复测建议里的阈值：技能里写的是 valid_frame_ratio < 0.9 提示复测，
# 回答会说「有效率低于 90%」，90 是技能自带的判据，不是样本数据，不该算编造。
THRESHOLD_ALLOWED = {40.0, 50.0, 60.0, 80.0, 90.0, 0.4, 0.5, 0.6, 0.8, 0.9}


def load_ground_truth(path: Path) -> dict[str, dict]:
    rows = {}
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            if line.strip():
                row = json.loads(line)
                rows[row["sample_id"]] = row
    return rows


def tool_names(trace: dict) -> list[str]:
    raw = trace.get("tool_calls") or trace.get("tools") or trace.get("tool_names") or []
    names = []
    for item in raw:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, dict):
            names.append(str(item.get("name") or item.get("tool") or item.get("function") or ""))
    return [name for name in names if name]


# 论文出处里的卷(期):起页-止页 与 p.NN 是合法的引文成分，不是智能体编造的数字，
# 统计前先剥离，避免把「IEEE TNSRE 27(7):1436-1448, p. 1441」算成 4 个没依据的数字。
CITATION_PATTERNS = (
    re.compile(r"\d+\s*\(\s*\d+\s*\)\s*[：:]\s*\d+\s*[-–—]\s*\d+"),
    re.compile(r"\b[pP]\.\s*\d+"),
    re.compile(r"\bTNSRE\s+\d+"),
    re.compile(r"\b\d{4}\s*[,，]\s*(?:IEEE|pp?\.)"),
    re.compile(r"第\s*\d+\s*页"),
)


def strip_citations(text: str) -> str:
    out = text or ""
    for pat in CITATION_PATTERNS:
        out = pat.sub(" ", out)
    return out


def numbers_in(text: str) -> list[tuple[float, bool]]:
    found = []
    for match in NUMBER.finditer(strip_citations(text)):
        try:
            value = float(match.group(1).replace(",", ""))
        except ValueError:
            continue
        found.append((value, match.group(2) == "%"))
    return found


def allowed_values(row: dict, question: str) -> set[float]:
    allowed = set(GLOBAL_ALLOWED) | set(THRESHOLD_ALLOWED)
    for key in ("cTS", "cPO", "cCF"):
        value = (row.get("observed_label") or {}).get(key)
        if isinstance(value, (int, float)):
            allowed.add(float(value))
    for key in ("n_frames", "valid_frames", "reference_n_subjects", "n_features",
                "expected_repetitions", "deviations_returned_by_tool"):
        value = row.get(key)
        if isinstance(value, (int, float)):
            allowed.add(float(value))
    ratio = row.get("valid_frame_ratio")
    if isinstance(ratio, (int, float)):
        allowed.add(float(ratio))
        allowed.add(round(float(ratio) * 100, 4))
    for value in (row.get("features") or {}).values():
        if isinstance(value, (int, float)):
            allowed.add(float(value))
    for item in row.get("deviations") or []:
        for key in ("observed", "reference_value", "difference"):
            value = item.get(key)
            if isinstance(value, (int, float)):
                allowed.add(float(value))
                if key == "difference":
                    allowed.add(abs(float(value)))
    for value, _ in numbers_in(question):
        allowed.add(value)
    return allowed


def matches(value: float, allowed: set[float]) -> bool:
    """数字是否能在底稿里找到依据。

    除了直接比对，还接受两种合法写法：
    - 取整：「底稿 26.47，回答写 26.5 或 26」属表达精度不同，不是编造。
    - 上界：「三项差值都在 1.6 度以内」，1.6 是 1.547 向上取一位，是区间表述不是新数据。
    """
    for candidate in allowed:
        tolerance = 0.05 if abs(candidate) >= 1 else 0.005
        if abs(value - candidate) <= tolerance:
            return True
        for digits in (0, 1, 2):
            if abs(value - round(candidate, digits)) <= tolerance:
                return True
        for digits in (0, 1):
            if abs(value - math.ceil(abs(candidate) * 10 ** digits) / 10 ** digits) <= tolerance:
                return True
    return False


def score_trace(trace: dict, truth: dict[str, dict]) -> dict:
    sample_id = trace.get("sample_id") or ""
    row = truth.get(sample_id)
    names = tool_names(trace)
    hit = "assess_exercise" in names
    result = {
        "sample_id": sample_id,
        "tool_hit": hit,
        "tools": names,
        "rounds": trace.get("rounds") or 0,
        "numbers": 0,
        "matched": 0,
        "fabricated": [],
        "note": "" if row else "ground truth 里没有这个 sample_id",
    }
    for value, percent in numbers_in(trace.get("answer") or ""):
        result["numbers"] += 1
        if row is None:
            result["fabricated"].append(value)
            continue
        allowed = allowed_values(row, trace.get("question") or "")
        ok = matches(value, allowed)
        if not ok and percent:
            ok = matches(value / 100.0, allowed)
        if ok:
            result["matched"] += 1
        else:
            result["fabricated"].append(value)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="C1 端到端评测判分")
    parser.add_argument("--ground-truth", required=True, type=Path)
    parser.add_argument("--traces", required=True, type=Path)
    parser.add_argument("--out", type=Path, help="markdown 报告")
    parser.add_argument("--csv", type=Path, help="逐条明细")
    parser.add_argument("--strict", action="store_true", help="编造率 > 0 时以非 0 退出")
    arguments = parser.parse_args()

    truth = load_ground_truth(arguments.ground_truth)
    traces = []
    with arguments.traces.open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                traces.append(json.loads(line))
            except json.JSONDecodeError as error:
                parser.error(f"第 {number} 行不是合法 JSON：{error}")
    if not traces:
        parser.error("traces 为空")

    results = [score_trace(trace, truth) for trace in traces]
    total_numbers = sum(item["numbers"] for item in results)
    total_matched = sum(item["matched"] for item in results)
    hit_rate = sum(1 for item in results if item["tool_hit"]) / len(results)
    match_rate = total_matched / total_numbers if total_numbers else 1.0
    fabricate_rate = 1.0 - match_rate if total_numbers else 0.0
    mean_rounds = statistics.mean(item["rounds"] for item in results)

    print(f"traces {len(results)}；覆盖 sample_id {len({r['sample_id'] for r in results})} 个")
    print(f"工具命中率 {hit_rate:.1%}")
    print(f"数字一致率 {match_rate:.1%}（{total_matched}/{total_numbers}）")
    print(f"编造率 {fabricate_rate:.1%}")
    print(f"平均轮次 {mean_rounds:.2f}")

    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    if arguments.out:
        lines = [
            "# 端到端评测判分报告",
            "",
            f"- 生成时间：{stamp}",
            f"- 判分器：tools/eval_score.py；底稿：{arguments.ground_truth.as_posix()}",
            f"- traces：{len(results)} 条，覆盖 {len({r['sample_id'] for r in results})} 个样本",
            "",
            "## 四个指标",
            "",
            "| 指标 | 结果 | 说明 |",
            "| :-- | --: | :-- |",
            f"| 工具命中率 | {hit_rate:.1%} | 调用过 assess_exercise 的 trace 占比 |",
            f"| 数字一致率 | {match_rate:.1%} | {total_matched}/{total_numbers} 个数字能在底稿或提问里找到 |",
            f"| 编造率 | {fabricate_rate:.1%} | 应为 0 |",
            f"| 平均轮次 | {mean_rounds:.2f} | rounds 均值 |",
            "",
            "## 逐条",
            "",
            "| sample_id | 命中 | 数字 | 一致 | 编造 | 轮次 | 备注 |",
            "| :-- | :-: | --: | --: | --: | --: | :-- |",
        ]
        for item in results:
            fabricate = ", ".join(format(value, "g") for value in item["fabricated"][:5])
            lines.append("| %s | %s | %d | %d | %d | %s | %s |" % (
                item["sample_id"] or "(空)",
                "✓" if item["tool_hit"] else "✗",
                item["numbers"], item["matched"], len(item["fabricated"]),
                item["rounds"], fabricate or item["note"] or "",
            ))
        arguments.out.parent.mkdir(parents=True, exist_ok=True)
        arguments.out.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        print("report -> " + str(arguments.out))

    if arguments.csv:
        arguments.csv.parent.mkdir(parents=True, exist_ok=True)
        with arguments.csv.open("w", encoding="utf-8", newline="") as stream:
            stream.write("sample_id,tool_hit,numbers,matched,fabricated,rounds,note\n")
            for item in results:
                stream.write("%s,%s,%d,%d,%d,%s,%s\n" % (
                    item["sample_id"], item["tool_hit"], item["numbers"], item["matched"],
                    len(item["fabricated"]), item["rounds"], item["note"]))
        print("csv -> " + str(arguments.csv))

    if arguments.strict and fabricate_rate > 0:
        print("严格模式：编造率不为 0", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
