#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""按组统计 cTS，并显式打印「这是描述性统计，不做检验」。

A 的第 9 章要引用组间梯度（E2），但那份表没有写清子集与 n，谁复算都对不上。
这个脚本把三种自然口径都算出来，每次输出都带上「用了哪个子集、n 是多少」：

    python tools/group_gradient.py --data-root D:/datasets/Kimore --subset all
    python tools/group_gradient.py --data-root D:/datasets/Kimore --subset es2
    python tools/group_gradient.py --data-root D:/datasets/Kimore --subset es2 \
        --cohort eval/cohort_67.csv

口径（缺一不可，输出里也会重复一遍）：
  * 只统计「标签整表通过校验」的受试者×动作组合：A2=受试者、C1/H1/M1 为对应动作的
    Ex#k 标题、三个分在量表区间内、cTS = cPO + cCF；
  * 每个动作读它自己的三列（Es1 = B/G/L … Es5 = F/K/P），不是一律读 Ex#2；
  * 组间差异只报均值/中位数与 n，不做检验、不谈显著。
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cohort_audit import read_xlsx  # noqa: E402

COLUMNS = {
    "Es1": ("B", "G", "L"), "Es2": ("C", "H", "M"), "Es3": ("D", "I", "N"),
    "Es4": ("E", "J", "O"), "Es5": ("F", "K", "P"),
}
RANGES = {"TS": (10, 50), "PO": (3, 15), "CF": (7, 35)}


def number(cells: dict, ref: str) -> float | None:
    value = cells.get(ref)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def valid_combo(cells: dict, subject: str, exercise: str) -> float | None:
    if str(cells.get("A2") or "").strip() != subject:
        return None
    columns = COLUMNS[exercise]
    scores = {}
    for column, metric in zip(columns, ("TS", "PO", "CF")):
        if cells.get(column + "1") != "clinical %s Ex#%s" % (metric, exercise[-1]):
            return None
        value = number(cells, column + "2")
        low, high = RANGES[metric]
        if value is None or not low <= value <= high:
            return None
        scores[metric] = value
    if abs(scores["TS"] - (scores["PO"] + scores["CF"])) > 1e-6:
        return None
    return scores["TS"]


def collect(root: Path, subset: str, cohort: set[str] | None):
    from cohort_audit import make_sample_id

    rows = []
    for book in sorted(root.glob("*/*/*/Es*/Label/ClinicalAssessment_*.xlsx")):
        parts = book.relative_to(root).parts
        if len(parts) < 6:
            continue
        group, subgroup, subject, exercise = parts[0], parts[1], parts[2], parts[3]
        if exercise not in COLUMNS:
            continue
        if subset == "es2" and exercise != "Es2":
            continue
        if cohort is not None:
            trial = book.name
            matched = any(make_sample_id(subject, key) in cohort for key in _trials(root, parts))
            if not matched:
                continue
        try:
            cells = read_xlsx(book)
        except Exception:
            continue
        value = valid_combo(cells, subject, exercise)
        if value is not None:
            rows.append((group + "/" + subgroup, subject, exercise, value))
    return rows


def _trials(root: Path, parts) -> list[str]:
    raw = root.joinpath(*parts[:-2], "Raw")
    return sorted({path.stem[-13:] for path in raw.glob("JointPosition*.csv")}) if raw.is_dir() else [""]


def main() -> int:
    parser = argparse.ArgumentParser(description="按组统计 cTS（描述性，不做检验）")
    parser.add_argument("--data-root", required=True, type=Path)
    parser.add_argument("--subset", choices=("all", "es2"), default="all")
    parser.add_argument("--cohort", type=Path, help="只统计这些 sample_id（eval/cohort_67.csv）")
    parser.add_argument("--json", type=Path, help="把结果写进 JSON")
    arguments = parser.parse_args()

    root = arguments.data_root.resolve()
    cohort = None
    if arguments.cohort:
        with arguments.cohort.open(encoding="utf-8", newline="") as stream:
            cohort = {row["sample_id"] for row in csv.DictReader(stream) if row.get("sample_id")}

    rows = collect(root, arguments.subset, cohort)
    by_group: dict[str, list[float]] = defaultdict(list)
    for group, _, _, value in rows:
        by_group[group].append(value)

    print("子集：%s；%s；有效组合 %d 个，受试者 %d 名"
          % (arguments.subset, "限定 cohort" if cohort else "全量", len(rows),
             len({row[1] for row in rows})))
    print("规则：A2=受试者 + 动作对应列标题 + 量表区间 + cTS=cPO+cCF；Es2 用 C/H/M，Es1 用 B/G/L，依次类推。")
    print()
    print("| 组 | n | cTS 均值 | cTS 中位数 |")
    print("| :-- | --: | --: | --: |")
    summary = {}
    for group, values in sorted(by_group.items()):
        summary[group] = {
            "n": len(values),
            "mean": round(statistics.mean(values), 2),
            "median": round(statistics.median(values), 2),
        }
        print("| %s | %d | %.2f | %.2f |" % (group, len(values), statistics.mean(values), statistics.median(values)))
    print()
    print("注意：以上是描述性统计，n 小、无检验、无配对设计；不能写「显著」「证明」「验证了分级能力」。")

    if arguments.json:
        arguments.json.parent.mkdir(parents=True, exist_ok=True)
        arguments.json.write_text(json.dumps({
            "subset": arguments.subset,
            "cohort": str(arguments.cohort) if arguments.cohort else None,
            "combos": len(rows),
            "subjects": len({row[1] for row in rows}),
            "groups": summary,
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        print("written " + str(arguments.json))
    return 0


if __name__ == "__main__":
    sys.exit(main())
