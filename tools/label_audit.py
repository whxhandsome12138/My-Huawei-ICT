#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""核对 KIMORE 临床评分表（ClinicalAssessment_*.xlsx）到底有多少有效标签。

为什么要有这个脚本：
    交接时出现过三个不同的数（77 人 391 段 / 80 段 / 76 段），
    争论的根源是「谁算有效」没有统一判据。这里把判据写死成四条，
    然后给出可复现的明细，避免再靠记忆对账。

判据（同时满足才算有效）：
    1. A2（受试者 ID）与所在目录名一致
    2. cTS ∈ [10, 50]、cPO ∈ [3, 15]、cCF ∈ [7, 35]（论文量表区间）
    3. cTS == cPO + cCF（数据集自洽关系，误差 < 1e-6）
    4. 三个分都不是空单元格

**每个动作读它自己的三列**：Es1 = B/G/L、Es2 = C/H/M、Es3 = D/I/N、Es4 = E/J/O、Es5 = F/K/P。
（旧版对所有动作都读 C2/H2/M2，等于永远拿 Ex#2 的分数当别的动作用，已修正。）

用法：
    python tools/label_audit.py --data-root D:/datasets/Kimore
    python tools/label_audit.py --data-root D:/datasets/Kimore --json label_audit.json

只依赖标准库，不需要 openpyxl。
"""
from __future__ import annotations

import argparse
import io
import json
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cohort_audit import read_xlsx  # noqa: E402

COLUMNS = {
    "Es1": ("B", "G", "L"), "Es2": ("C", "H", "M"), "Es3": ("D", "I", "N"),
    "Es4": ("E", "J", "O"), "Es5": ("F", "K", "P"),
}
RANGES = {"TS": (10, 50), "PO": (3, 15), "CF": (7, 35)}


def cell(cells: dict, ref: str) -> float | None:
    value = cells.get(ref)
    if isinstance(value, str):
        value = value.strip()
        try:
            return float(value)
        except ValueError:
            return None
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def audit_book(path: Path, subject: str, exercise: str) -> dict:
    try:
        cells = read_xlsx(path)
    except (OSError, zipfile.BadZipFile, ET.ParseError, KeyError):
        return {"valid": False, "reasons": ["工作簿读不出来"], "cTS": None, "cPO": None, "cCF": None}
    a2 = str(cells.get("A2") or "").strip()
    columns = COLUMNS[exercise]
    scores = {}
    for column, metric in zip(columns, ("TS", "PO", "CF")):
        scores[metric] = cell(cells, column + "2")
    reasons = []
    if a2 != subject:
        reasons.append("ID 不符（表内 %s）" % (a2 or "空"))
    parsed = scores["TS"], scores["PO"], scores["CF"]
    if any(value is None for value in parsed):
        reasons.append("有空单元格")
    else:
        for metric in ("TS", "PO", "CF"):
            low, high = RANGES[metric]
            if not low <= scores[metric] <= high:
                reasons.append("%s 越界 %s" % (metric, scores[metric]))
        if abs(scores["TS"] - (scores["PO"] + scores["CF"])) > 1e-6:
            reasons.append("cTS≠cPO+cCF（%s vs %s）" % (scores["TS"], round(scores["PO"] + scores["CF"], 3)))
    return {
        "valid": not reasons,
        "reasons": reasons,
        "cTS": scores["TS"], "cPO": scores["PO"], "cCF": scores["CF"],
        "a2": a2,
        "columns": "".join(columns),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="核对 KIMORE 临床评分表的有效标签数")
    parser.add_argument("--data-root", required=True, type=Path, help="KIMORE 根目录（其下为 CG/ 与 GPP/）")
    parser.add_argument("--json", type=Path, help="把逐条明细写进这个文件")
    arguments = parser.parse_args()

    root = arguments.data_root.resolve()
    if not root.is_dir():
        parser.error("--data-root 不是目录：" + str(root))

    rows = []
    for book in sorted(root.glob("*/*/*/Es*/Label/ClinicalAssessment_*.xlsx")):
        parts = book.relative_to(root).parts
        if len(parts) < 6 or parts[3] not in COLUMNS:
            continue
        group, subgroup, subject, exercise = parts[0], parts[1], parts[2], parts[3]
        result = audit_book(book, subject, exercise)
        rows.append({
            "group": group, "subgroup": subgroup, "subject": subject, "exercise": exercise,
            "file_id": book.name, **result,
        })

    if not rows:
        parser.error("没有找到 ClinicalAssessment_*.xlsx，检查 --data-root")

    valid = [row for row in rows if row["valid"]]
    invalid = [row for row in rows if not row["valid"]]
    by_subject = defaultdict(set)
    for row in valid:
        by_subject[row["subject"]].add(row["exercise"])

    summary = {
        "data_root": str(root),
        "workbooks": len(rows),
        "subjects_total": len({row["subject"] for row in rows}),
        "valid_combos": len(valid),
        "invalid_combos": len(invalid),
        "subjects_with_valid": len(by_subject),
        "subjects_all_five": sum(1 for _, exercises in by_subject.items() if len(exercises) == 5),
        "subjects_at_least_one": len(by_subject),
        "valid_by_group": dict(Counter(row["group"] + "/" + row["subgroup"] for row in valid)),
        "invalid_by_subject": dict(Counter(row["subject"] for row in invalid)),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print()
    print("无效组合明细（%d 条）：" % len(invalid))
    for row in sorted(invalid, key=lambda item: (item["subject"], item["exercise"])):
        print("  %-8s %s  列 %s  %s" % (row["subject"], row["exercise"], row["columns"], "; ".join(row["reasons"])))

    if arguments.json:
        arguments.json.parent.mkdir(parents=True, exist_ok=True)
        arguments.json.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=2) + "\n",
                                  encoding="utf-8", newline="\n")
        print("\nsaved: " + str(arguments.json))
    return 0


if __name__ == "__main__":
    sys.exit(main())
